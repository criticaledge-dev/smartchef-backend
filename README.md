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
