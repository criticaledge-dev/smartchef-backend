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
