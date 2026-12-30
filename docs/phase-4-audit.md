# SmartChef Aşama 4 entegrasyon denetimi

29 Aralık 2026 · `feature/user-profile` · başlangıç `35a67e4`

## Kapsam ve kurulum

Fetch sonrası yerel dal origin ile aynıydı. origin/main üzerindeki sekiz
commit, 73 dosya, profil ve beslenme servisleri, JWT sınırları, migration'lar,
belgeler ve Flask uyumluluğu incelendi. Başlangıç çalışma ağacı temizdi.

Docker Engine 29.9.2 ve Compose 5.6.1 ile ayrı proje, geçici kimlik bilgileri,
dinamik loopback portu ve boş PostgreSQL 17 volume'u kullanıldı. README akışı
izolasyon için bu ayarlarla çalıştırıldı. Önbelleksiz build, migrate, migrate
--check, makemigrations --check --dry-run, Django check ve pip check geçti.
Seed önce 20 sonra 0 malzeme ekledi. 13 bilimsel kaynak kaydı bulundu.
Backfill boş veritabanında ve mevcut snapshot'larla iki kez çalıştırıldığında
yeni kayıt üretmedi. Geçici proje, imaj ve ayar dosyaları kaldırıldı.
Ana API yeniden oluşturuldu. 88 Python ve bağımlılık dosyasının SHA-256
değerleri çalışma ağacıyla eşleşti. Ana veritabanı korundu, sağlık kontrolü geçti.

## Test sonuçları ve veri izolasyonu

- Başlangıçta 159 Django testi geçti. İki regresyon ve bir HTTP testi ile
  son durumda 162 Django ve 1 Flask testi geçti.
- `docker compose exec api python manage.py test core.test_phase_four`
  ayrı test veritabanında HTTP sunucusu açar. Aynı akış izole Compose API'sine
  de uygulandı. İki hesap, kayıt, giriş, profil, malzeme, diyet, mutfak,
  öğün saatleri, özel yüzdeler, spor takvimi, plan, kilo, geçmiş, analiz,
  su, besinler, yenileme ve çıkış doğrulandı.
- Diğer hesap snapshot'ı okuyamadı, su kaydını değiştiremedi veya silemedi.
  Gövdeden hesap atama reddedildi. Eski ve iptal edilen refresh token 401,
  diğer hesabın tokenıyla çıkış 403 döndürdü. Genel kaynak ve yöntem
  yanıtları oturumla değişmedi. İzole API log taramasında e-posta, parola
  alanı, JWT veya traceback görülmedi. Erişim loglarında yol ve UUID kalabilir.
- DRF istemcisiyle 46 korumalı yöntem ve yol JWT olmadan 401 döndürdü.
  30 yetkili GET için yakalanan SQL'de INSERT, UPDATE veya DELETE yoktu.
  Eşzamanlı aynı su isteği tek kayıtla 201 ve 200 döndürdü. Snapshot yarışında
  tek kayıt oluştu. Atomik geri alma ve kullanıcıya özel benzersizlik testleri geçti.

## Bağımsız kontroller

23 yaş, 178 cm, 85 kg, male/light örneğinde REE 1852,5, TDEE 2547,1875,
EER 3079,68 ve kilo verme hedefi 2771,712 kcal çıktı. 81 kg'da hedef
2717,928 ve 75 kg'a ilerleme %40 oldu. Manuel 2400 kcal aktivite ve kişi
sayısı değişince korundu. %20/50/30 için 120/300/80 g tam 2400 kcal verdi.
Üç spor günüyle haftalık 16800 kcal, pazartesi öğünleri 520/1040/1040 kcal
oldu. Pazartesi dinlenmeye alındığında serbest şeker referansı 65'ten
56,25 g'a geçti. 1330/2500 ml %53,2 verdi.

Test paketi ayrıca sabit gram ve döngü çakışmasını, strict diyetleri,
öğün değişiminde eski yüzdeleri, eksik profili, desteklenmeyen hesapları,
hedef dönemlerini, su hedefi geçmişini ve katı/kapsayıcı sınırları kapsıyor.
Kaynak kontrolünde [Health Canada](https://www.canada.ca/en/health-canada/services/food-nutrition/healthy-eating/dietary-reference-intakes/tables/equations-estimate-energy-requirement.html),
[Mifflin](https://pubmed.ncbi.nlm.nih.gov/2305711/),
[WHO](https://www.who.int/news-room/fact-sheets/detail/healthy-diet) ve
[FDA](https://www.fda.gov/food/nutrition-facts-label/added-sugars-nutrition-facts-label)
ile ilgili denklemler ve referanslar karşılaştırıldı. Aktivite eşlemesi,
hedef yüzdeleri ve plan dağıtımı ürün varsayımlarıdır. [Hesap ayrıntıları](scientific-references.md).

## Yeniden üretilen ve düzeltilen hatalar

1. 1 Ocak 2026'dan başlayarak haftada 0,11 kg düşen yedi ölçümde
   85 kg'dan 83,68 kg'a kesişim 26 Mart yerine 27 Mart çıkıyordu.
   Günlük eğimi önce bölmek yerine regresyon oranı son bölmeye kadar
   korundu. Denklem ve eşikler aynı kaldı.
2. Chicago'da 3 Kasım 2024 saat 01.30 −05.00 için su kaydının aynı
   anahtarla tekrarı 409 dönüyordu. UTC karşılaştırmasıyla aynı an 200,
   aynı yerel saat −06.00 ise farklı an olduğu için 409 döndü.

Her iki regresyon testi düzeltme öncesi başarısız oldu, sonrasında geçti.

## Performans, API uyumluluğu ve kalan işler

JWT dahil günlük ve haftalık plan 14'er sorgu kullandı. Gün sayısıyla
artan N+1 gözlenmedi. 50 günlük su geçmişi testinde üst sınır 3 sorgu.
Kullanıcı ve zaman indeksleri mevcut. Yeni indeks veya şema değişikliği
gerekmedi. Plan ve snapshot için tüm diyet gruplarını okumak sabit ek
maliyet getiriyor. Uzun dönem su grupları sayfalama öncesi bellekte
oluşuyor. Kilo geçmişi sayfasız. Yük testi yapılmadı.

[JSON türleri ve hata biçimleri](../README.md#mobil-istemci-için-json-sözleşmesi)
belgelendi. API yolları ve yanıt şemaları korundu. 10.0.2.2 Host başlığıyla
sağlık kontrolü geçti. Emülatör üzerinde bağlantı sınanmadı. Sunucunun
America/Chicago gün sınırı Türkiye saatiyle farklıdır. Geçmiş ölçümlerin
gününü kaydırmamak için ayar değiştirilmedi. Kullanıcı saat dilimi ve
geçmiş veri politikası mobil sürümden önce kararlaştırılmalı.

## Merge kararı

**YES** — Yerelde test edilen düzeltmeler ve testler dahil Aşama 4 için
engelleyici bulgu kalmadı. Uzak daldaki 35a67e4 bu düzeltmeleri içermiyor.
Commit, push, merge veya PR yapılmadı.
