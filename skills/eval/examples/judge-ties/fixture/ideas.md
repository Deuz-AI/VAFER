# Fikirler

1. Makbuzsuz 'bitti' kapanışı engelleyen Stop hook — son mesajdaki "testler geçti" türü iddia için aynı turda exit 0 veren bir test komutu yoksa kapanışı engeller
2. Tek tekrar eden düzeltmeden tek CLAUDE.md kuralı — son oturumlardaki en sık kullanıcı düzeltmesi için tek satırlık kural önerir, sonra tekrar sayısını ölçer
3. Oturum kayıtlarından kanıtlı hook kuralları üret — tekrar eden başarısız araç çağrılarından hook ya da izin kuralı önerir, eski çağrıları yeniden oynatıp önlenecek hata sayısını hesaplar
4. Oturumda token ve süre israfı otopsisi — her araç çağrısını hamle olarak işaretler, boşa gidenleri bulur ve israf oranını hesaplar
5. Kara kutu: oturum kaydından olay raporu — başarısız bir oturumdan zaman çizelgesi ve satır numarasıyla doğrulanmış kök neden çıkarır, tek bir kural önerir
6. Doğrulanmış devam/devir durum kartı — gün sonu devam kartındaki her dal, dosya ve komutun gerçekten var olduğunu ve çalıştığını doğrular
7. Build öncesi plan-lint — planda test komutu, dalga içi dosya çakışması, bağımlılık döngüsü ve zaten yeşil olan testleri script ile tarar
8. vafer:spec: fikirden test komutlu plana — brainstorm konsept kartını build'in okuyabileceği, her görevi test komutlu bir plana çevirir
9. Plan-teslim kapsama matrisi: söz verilen her madde yapıldı mı — plandaki her kabul kriterini diff hunk'larına ve geçen testlere eşler
10. Yüz kat bütçe yerine yüz kat tekrar — aynı test komutunu 20 kez farklı sıralarla çalıştırıp kararsız testleri listeler
11. Kırmızı takım tatbikatı: plana karşı savaş oyunu — plana karşı başarısızlık senaryolarını test dosyasına çevirir ve kaçının gerçekten kırmızı olduğunu sayar
12. Mutfak mise en place: işe başlamadan hazırlık — uzun bir çalışmadan önce bağımlılık, test komutu, disk ve git temizliğini script ile tarar
13. Uçuş öncesi kontrol listesi: vafer:preflight — repoya özel kontrol listesinin her maddesini bir komuta bağlar, hepsi exit 0 ise "kalkış izni" makbuzu yazar
14. Hata için başarısız test yarışı — issue metninden paralel ajanlar repro testi yazar, yalnız HEAD'de kırmızı dönen kabul edilir
15. vafer:bisect-why — regresyonun nedenini makbuzla bul — bisect ile suçlu commit'i, hunk geri alma ile sorumlu hunk'ı exit kodlarıyla kanıtlar
16. Bisect'ten aşıya: regresyonu kalıcı teste çevir — suçlu commit'te kırmızı, ebeveyninde yeşil dönen bir regresyon testi yazar ve iki exit kodunu saklar
17. vafer:premortem — başarısızlığı yaz, tuzağa çevir — "proje neden çöktü" hikâyelerini çalıştırılabilir tripwire'lara çevirir
18. Ajanlarla mutasyon testi — build sonrası koda küçük mutasyonlar yapar ve öldürülen mutant oranını raporlar
19. vafer:prune — ekleyen değil silen build — ölü kod ve kullanılmayan dosyaları siler, yalnız testler exit 0 verirse commit eder
20. Bağımlılık yükseltmelerini paralel worktree'de dene — her paketi ayrı worktree'de yükseltip hangisinin neyi kırdığını tabloya döker
21. vafer:stranger — bağlamsız ajan repoyu kurabiliyor mu — taze bir ajan yalnız dokümanla projeyi kurmaya çalışır, takıldığı yer doküman açığı olarak raporlanır
22. Satır numarası makbuzlu repo tanıtım haritası — mimari özetteki her cümleyi dosya:satır ve alıntıyla verir, script satırı kontrol eder
23. README'deki her komut gerçekten çalışıyor mu — dokümandaki kod bloklarını temiz worktree'de çalıştırıp çürüyenleri listeler
24. Arkeolojik kazı: katman katman kod tarihi — bir satırın neden var olduğunu commit hash'leriyle açıklar, script hash'lerin o satırı değiştirdiğini kontrol eder
25. vafer:claim-audit — kod yorumları gerçeği söylüyor mu — docstring ve README'deki davranış iddialarını çalıştırılabilir kontrollere çevirir
26. Commit hash makbuzlu sürüm notları — her maddesi aralıktaki bir commit'e bağlı sürüm notu yazar
27. vafer:drift — dokümanla kod arasındaki kayma bekçisi — CLI bayrakları, env değişkenleri ve public fonksiyonlarla doküman arasındaki küme farkını sıfırlar
28. vafer:verify — iddia listesini makbuzla doğrula — var olan bir metindeki olgusal iddiaları kaynakla karşılaştırıp yeşil/kırmızı tablo üretir
29. vafer:refute — raporu çürütmeye çalışan karşı ekip — research raporunun her ana iddiası için karşı kanıt arar ve ayakta kaldı / tartışmalı / çürütüldü etiketi verir
30. Eski raporu yeniden çek, bayatlamayı göster — saklı kaynak kopyasını bugünkü sayfayla karşılaştırıp değişti / aynı / kayboldu diff'i üretir
31. Hiç internet yok: çevrimdışı kanıt kasası — yerel PDF ve notları web'e çıkmadan, dosya-sayfa-satır makbuzuyla araştırır
32. Sıfır ajan: yalnız script çalışan denetim — eski run klasörlerinde makbuz eksiklerini, ölü linkleri ve bayat tarihleri model çağırmadan listeler
33. Run klasörleri için hash zincirli makbuz defteri — biten run'ları append-only hash zincirine ekler, sonradan değiştirilmediklerini kanıtlar
34. vafer:replicate — iddia edilen benchmark'ı yeniden üret — performans iddiasını yerelde N kez ölçüp medyan ve sapmayı iddiayla karşılaştırır
35. Kanıtı değişen kararlar için ADR alarmı — ADR gerekçelerini research olgularına bağlar, kanıtı değişen kararları işaretler
36. Makbuz hattına sahte olgu ekle: denetçi yakalıyor mu — rapora sahte olgular yerleştirip kontrol hattının yakalama oranını ölçer
37. Çift kör ilaç denemesi: vafer:trial — iki prompt ya da skill sürümünü etiketsiz hakemlere puanlatır, kimliği puanlar kilitlendikten sonra açar
38. Skill tetiklenme karışıklık matrisi — etiketli isteklerle hangi skill'in tetiklendiğini ölçüp karışıklık matrisi çıkarır
39. vafer:shrink — aynı skoru veren en kısa metin — bir SKILL.md ya da CLAUDE.md'nin skoru düşürmeyen en kısa sürümünü bulur
40. vafer:evolve — paket kendi skill'lerini geliştirsin — eval skorunu artıran ve hijyen testlerini geçen SKILL.md değişikliklerini ayrı dalda commit eder
41. Çok cesur: VAFER kendi sonraki skill'ini yazar — oturum dökümlerinde tekrar eden elle yapılmış işlerden taslak SKILL.md ve test dosyası üretir
42. Aynı girdiyle üç koşu: tekrarlanabilirlik skoru — aynı görevi üç kez koşup sonuçların kesişimini Jaccard ile ölçer
43. Build öncesi tahmin, sonrası Brier kalibrasyon skoru — görev başına tahminleri build ledger'ıyla karşılaştırıp Brier skoru hesaplar
44. vafer:decide — kararı ölçülebilir kriterlerle kayda geçir — seçenekler için prototip kurar, sayısal kriterlerle ölçer ve makbuzlu ADR commit eder
45. Yüz model tek soruya oy verir: konsensüs ölçer — beş bağımsız ajanın yanıtlarından uyum oranı çıkarır, düşük uyum araştırma gerektiğini gösterir
46. Borsa piyasası: ajanlar fikirlere bahis oynar — ajanlar açık sorulara sanal parayla bahis yapar, sorular çözüldükçe kalibrasyon skoru birikir
