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
Parola ve Django anahtarını paylaşmayın. PostgreSQL parolası ilk volume kurulumunda uygulanır.

```powershell
if (-not (Test-Path .env)) {
    py -3.13 -c "import secrets,pathlib; template=pathlib.Path('.env.example').read_text(); open('.env','x').write(template.replace('DJANGO_SECRET_KEY=', 'DJANGO_SECRET_KEY='+secrets.token_hex(48)).replace('POSTGRES_PASSWORD=', 'POSTGRES_PASSWORD='+secrets.token_hex(32)))"
}
```

İlk çalıştırmada ve backend kodu değiştiğinde imajı yeniden oluşturun.

```powershell
docker compose up -d --build --wait
docker compose exec api python manage.py migrate
docker compose exec api python manage.py check
curl.exe -i http://127.0.0.1:8000/health/
```

GET /health/ kimlik doğrulaması istemez. PostgreSQL üzerinde SELECT 1 başarılıysa
HTTP 200 ve `{"status":"ok"}`, bağlantı hatasında HTTP 503 ve `{"status":"error"}` döner.
Android emülatöründen http://10.0.2.2:8000/health/ adresini kullanın.

Testleri çalıştırın (Flask testi için kökteki sanal ortam gerekir).

```powershell
docker compose exec api python manage.py test
.\.venv\Scripts\python.exe -B -m unittest -v
```

Servisleri durdurmak için `docker compose down`, tekrar başlatmak için
`docker compose up -d --wait` çalıştırın. PostgreSQL verileri postgres_data
volume içinde kalır. Verileri korumak için down komutuna -v eklemeyin.
