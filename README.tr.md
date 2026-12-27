<p align="center">
  <img src="docs/assets/cover.png" alt="Anka Code: Kodu yazar. Testleri çalıştırır. Bozulanı düzeltir." width="820">
</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue.svg" alt="License: MIT"></a>
  <a href="https://www.python.org/downloads/"><img src="https://img.shields.io/badge/python-3.9%2B-blue.svg" alt="Python 3.9+"></a>
</p>

<p align="center">
  <a href="README.md">English</a> · <b>Türkçe</b>
</p>

Anka Code, terminalde çalışan bir kodlama yardımcısıdır. Ne istediğini kendi
cümlelerinle yazarsın; projeyi okur, değişikliği yapar, testleri çalıştırır ve
bozduğunu düzeltir. Her adımı görürsün, "bunu geri al" dersen hepsi geri alınır.

![Anka bir hatayı buluyor, düzenlemeden önce soruyor, düzeltiyor ve testi çalıştırıyor](docs/assets/demo.gif)

<p align="center"><sub>Ekran gerçek. Görsel hep aynı kalsın diye cevaplar hazır bir metinden geliyor.</sub></p>

## Neden Anka

Çoğu ajan testler yeşil olunca durur. Zayıf modeller ise hiçbir şey kanıtlamayan testler yazar. Anka daha
fazlasını sorar:

| | |
| --- | --- |
| **Test gerçekten işe yarıyor mu?** | Yeni testler eski kodda başarısız olmalı. Hiçbir testin çalıştırmadığı yeni satırları söyler, `<` gibi sınırları tersine çevirip testlerin fark edip etmediğine bakar (Python, JavaScript, Go). |
| **Başka ne değişti?** | Aynı çağrılar eski ve yeni kodda çalışır (Python). Yanıtlar ayrılıyorsa model bunu görür. |
| **Verilen söz tutuldu mu?** | Belirtimdeki gereksinimler rastgele girdili denetimlere dönüşür. Bir denetim, ancak hafifçe bozulmuş bir kopyayı yakalarsa sayılır. |
| **İki iş birbirine uyuyor mu?** | Her iş kendi kopyasında yürür. Anka aynı koda dokunanları söyler, birlikte test eder, sonra projeye alır. |
| **Hangi model daha iyi yaptı?** | `anka run --race A,B "görev"` modelleri yarıştırır. Her deneme diğerlerinin testlerinden de geçmelidir. |
| **Tek başına neye karar verdi?** | Her istek bir şeyleri açık bırakır. Anka neye karar verdiğini ve öbür seçeneği listeler; "birinciyi değiştir" dersen yalnızca o değişir. |
| **Sayfa gerçekten çalışıyor mu?** | Anka istediğin şeyi gerçek bir tarayıcıda tıklayıp yazarak dener, adımları da modelsiz yeniden koşan bir test olarak saklar. İzin verdiğin siteleri de kullanır, göndermeden ve satın almadan önce sorar. |
| **Başka bir yol daha mı iyi?** | "İkinci isteğime dön, tabloyla dene." Dosyalar da o ana döner, ayrı bir kopyada; iki yolu karşılaştırır, birini alırsın. |
| **Ücretsiz hak biterse?** | Sıradaki ücretsiz kaynak aynı sohbette sürdürür, asla ücretli bir model değil. Hepsi dinleniyorsa Anka bekler ve kendiliğinden devam eder. |
| **Ya yanlışsa?** | "Bunu geri al" son isteği geri alır. Pencerede tek dosyayı ya da tek parçayı da alabilirsin. |

Ücretsiz ve yerel modellerle çalışır, dosya değiştirmeden önce sorar, komutları korumalı alanda tutar.

## Kurulum

macOS ve Linux'ta, Git ve Python 3.9 veya üstüyle (ya da [uv](https://docs.astral.sh/uv) ile):

```bash
curl -LsSf https://raw.githubusercontent.com/th3n3xtg3n3ration/anka-code/main/install.sh | sh
```

Ya da Windows'ta da çalışan pipx ile:

```bash
pipx install git+https://github.com/th3n3xtg3n3ration/anka-code.git
```

Her sürüm Apple ve Intel işlemcili Mac'lerde, Intel/AMD ve ARM işlemcili Linux ve Windows'ta sınanır.
Windows'ta Python projelerinin testleri, yönetici hakkı istemeyen kendi korumalı alanında çalışır;
komutlar önce sana sorar. Diğer dillerin testleri için Anka'yı WSL içine kur.

Bir model seç. OpenRouter'da ücretsiz modeller var; çalışan
[Ollama](https://ollama.com) modelleri ise kendiliğinden bulunur:

```bash
anka login --provider openrouter
```

Sonra bir projeye girip başlat:

```bash
cd projem
anka
```

Pencere mi istersin? `anka desktop` açar. Tarayıcıda bir sayfa değil, bir uygulamadır; gerekeni sorup kurar.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/desktop-dark.tr.png">
  <img src="docs/assets/desktop-light.tr.png" alt="Anka Desktop: tek sütunda istek, cevap ve kutunun içindeki soru; değişen dosyalar küçük bir düğmede">
</picture>

<p align="center"><sub>Örnek verilerle Anka Desktop.</sub></p>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/spec-dark.tr.png">
  <img src="docs/assets/spec-light.tr.png" alt="Anka Desktop içinde bir plan: belirsiz ve eksik noktalar, metni değişmiş bitmiş bir görev ve her gereksinimin durumu">
</picture>

<p align="center"><sub>Söylemeyi unuttuğun durum ve değişen bir cümlenin hangi bitmiş işe dokunduğu. Örnek verilerle.</sub></p>

## Neler yapar

**Sen konuşursun, o yapar**

- Komut ezberletmez: "ne kadar harcadım?", "testler geçene kadar uğraş", "önce planla".
- Çalışırken dinler. İstediğin an yaz; Anka sonraki adımında okur. `/side` işin yanında soru sorar.
- Ne bulduğunu ve sırada ne olduğunu söyler. Her adım bir satır; gerisi `Ctrl+T` ile açılır.
- On bir dil konuşur; `/language` ile değiştirirsin. `/voice` bilgisayarındaki konuşma programıyla sesli istek alır.
- Resim ve PDF alır: terminale sürükle ya da `Ctrl+V` yap.

**Kendini denetler**

- Testlerini projenin bir kopyasında çalıştırır, bozduğunu onarır: Python, JavaScript, Go, Rust, Java,
  Ruby, Swift ya da kendi komutun.
- Linter'larını çalıştırır, değiştirdiği şeyin kullanıldığı yerlere bakar.
- Planı, kanıtını yanında taşıyan gereksinimlere çevirir. Bir cümleyi değiştirirsen yalnızca ona dokunan
  iş yeniden yapılır.
- Değiştirdiği web sayfasını açıp neyin bozuk olduğunu görür. `/point` ile ya da pencerede tıklayarak
  hangi öğeyi kastettiğini gösterirsin; öncesinin ve sonrasının resmi gelir.

**Söz sende kalır**

- Dosya değişmeden önce farkı görürsün. `Shift+Tab` serbest düzenlemeye ya da yalnızca planlamaya geçirir.
- Sen izin vermedikçe komutlar internetsiz, şifrelerine ve proje dışına erişmeden çalışır.
- Bilgisayarı ya da uzaktaki `main` dalını silecek komutlar, evet desen bile çalışmaz.
  `never_write: [docs/legal]` bir yeri her değişikliğe kapatır.
- `anka why app.py:12` bir satırın arkasındaki isteği, testlerini ve seçimlerini söyler.
- Başkasının projesindeki talimatlar ve beceriler sana sorulmadan geçerli olmaz.
- `/new private`, bitince bu bilgisayarda hiçbir şey bırakmayan bir konuşma başlatır.
- İş bitince bir kart neyin test edildiğini, neyin edilmediğini ve kaça mal olduğunu söyler.

**Sen yokken sürdürür**

- `anka work` sıradaki işleri yapar, yalnızca testleri geçen değişiklikleri uygular. `/goal` bir komut
  başarılı olana dek çalışır, `/loop` bir isteği yineler.
- `/recipe release`, okuyabildiğin adımlardan oluşan bir planı izler: kimi adım bakar, kimi dosya
  değiştirir, her birini bir komut kanıtlar. Yarıda kalan iş kaldığı yerden sürer.
- "Her sabah dokuzda testleri çalıştır" konsol kapalıyken de işler; `anka always on` bunu bilgisayarla
  birlikte başlatır.
- `/helper reviewer`, projen için kendi notları, görevleri ve hedefi olan bir yardımcıyla çalışır.
- "Testler bitince haber ver" modelsiz izler, beklemek para tutmaz.
- `anka issue 12` bir GitHub sorununu test edilmiş bir pull request'e çevirir, `anka ci` başarısız
  denetimleri onarır, `anka review` bir pull request'i inceler.
- "Siteyi dene" projeni arka planda başlatır, sayfalarını açar, düğmelere basar ve neyin bozuk olduğunu resimle
  söyler. İmlecini görürsün, sayfayı istediğin an devralırsın.
- "Telefonumu bağla" işi evdeki telefonunda gösterir; oradan yazılıp yazılamayacağına sen karar verirsin.
  `/away` kaçırdıklarını anlatır.
- `/sessions` ile açık konuşmalar birbirine iş verir ve soru sorar. `/crew` birkaç yardımcıyı tek amaçta toplar.
- `anka keep` terminali kapatsan da konsolu açık tutar; `anka attach` onu yeniden gösterir.
- Slack, Discord, Teams ve Telegram'dan iş alır, yalnızca adını verdiğin kişilerden.
- En çok dört alt ajan aynı anda bütün birer iş alır.

**Düzenine uyar**

- Modeller: Anthropic, OpenAI, Gemini, DeepSeek, OpenRouter, Bedrock, Vertex, Ollama ya da OpenAI protokolünü konuşan
  herhangi bir sunucu. Ücretsiz kaynaklar birbirinden devralır, ücretliler yalnızca sen adını verirsen.
- Kendi bulutun: "Lagari'ye bağlan" dersen Anka, Lagari Core projelerini okur, senin orada
  onaylayacağın planlar hazırlar, iş başlatır, izler ve durdurur.
- Tek cümleyle eklenen MCP sunucuları, eklentiler (`anka plugin add sahip/depo`), beceriler, kendi ajanların ve kendi komutların.
- [VS Code](editors/vscode), betikler (`anka run --json`) ve REST API.
- `anka bench` hangi modelin sana yettiğini ölçer, Anka'yı başka ajanlarla karşılaştırır.

![Anka farkı gösterip düzenlemeden önce soruyor](docs/assets/question.png)

## Günlük kullanım

Bunların hepsi için düz cümle yeter. Komutlar, kısa yolu sevenler için duruyor.

| Yaz | Ne yapar |
| --- | --- |
| `bozuk testi düzelt` | Ne istersen kendi cümlenle iste |
| `@src/app.py` · `@ekran.png` | Bir dosyayı ya da resmi gösterir |
| `!git status` | Komutu kendin çalıştırırsın |
| `/plan` | Dosyalara dokunmadan önce planlar |
| `/review` · `/commit` · `/pr` | Değişiklikleri inceler, commit eder, pull request açar |
| `/goal pytest` · `/loop 5m …` | Bir komut başarılı olana dek çalışır ya da bir isteği yineler |
| `son yaptığını geri al` | Komutların yaptığı her şeyi böyle de isteyebilirsin |
| `/recipe` · `/helper` | Kayıtlı bir planı çalıştırır ya da işi hatırlayan bir yardımcıya verir |
| `/find sözler` | Bu konuşmada, komutların tüm çıktısıyla birlikte arar |
| `/undo` · `/undo 3` · `/redo` | Son isteği ya da daha eski birini geri alır, sonra geri getirir |
| `/why app.py:12` | Bir satırı hangi isteğin yazdığını ve neyin sınadığını gösterir |
| `/away` | Sen yokken ne bittiğini, neyin seni beklediğini gösterir |
| `/remember` | Sonraki konuşmalar için not alır |
| `/model` · `/theme` | Modeli, renkleri ve maskotu seçer |
| `/help` | Geri kalan her şeyi gösterir |

## Belgeler

Ayrıntılı belgeler İngilizcedir.

- [Kullanım kılavuzu](docs/usage.md): komutlar, tuşlar, gözetimsiz çalışma, ayarlar, API
- [Yol haritası](ROADMAP.md): sırada ne var, bir adım ne zaman bitmiş sayılır
- [Mimari](docs/architecture.md) ve [bilinen sınırlar](docs/limits.md)
- [Güvenlik](SECURITY.md) · [Katkı](CONTRIBUTING.md) · [Değişiklikler](CHANGELOG.md)

Anka Code daha genç: 0.30 bir alfa sürümü. Sürüm kontrolündeki projelerde kullan ve
değişiklikleri yayına almadan önce oku.

## Lisans

[MIT](LICENSE)
