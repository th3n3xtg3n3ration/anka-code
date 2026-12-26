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

<p align="center"><sub>Ücretsiz bir modelle gerçek bir oturum, gerçek hızında.</sub></p>

## Kurulum

macOS ve Linux'ta, Git ve Python 3.9 veya üstüyle (ya da [uv](https://docs.astral.sh/uv) ile):

```bash
curl -LsSf https://raw.githubusercontent.com/th3n3xtg3n3ration/anka-code/main/install.sh | sh
```

Ya da Windows'ta da çalışan pipx ile:

```bash
pipx install git+https://github.com/th3n3xtg3n3ration/anka-code.git
```

Windows'ta korumalı alan olmadığı için Anka değişikliklerini henüz test edemez. Her
şeyiyle kullanmak için WSL içine kur.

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

## Neler yapar

- **Komut ezberletmez.** "Ne kadar harcadım?", "testler geçene kadar uğraş", "önce planla":
  kendi cümlenle söyle, Anka bunu yapan komutu kendisi çalıştırır.
- **Yaptığını test eder.** Değişiklikten sonra testlerini (Python, JavaScript, Go,
  Rust, Java, Ruby, Swift ya da kendi komutun) projenin bir kopyasında
  çalıştırır, kendi bozduğunu onarır. Yeni testlerinin değişiklik olmadan
  başarısız olduğunu da denetler, hiçbir testin çalıştırmadığı yeni satırları
  söyler ve `<` gibi sınırları tersine çevirip testlerin bunu fark edip etmediğine
  bakar (Python, JavaScript, Go).
- **Önce sorar.** Dosya değişmeden önce farkı görürsün. `Shift+Tab` serbest
  düzenlemeye ya da yalnızca planlamaya geçirir.
- **Korumalı alanda kalır.** Komutlar internetsiz, şifrelerine ve proje dışına
  erişmeden çalışır; istersen tek tek izin verirsin.
- **Çalıştırıp dener.** Geliştirme sunucunu başlatır, çıktısını okur, sonra durdurur.
- **Geri döner.** `/undo`, son isteğin değiştirdiği her şeyi geri alır.
- **Çalışırken dinler.** İstediğin an yaz; Anka sonraki adımında okur.
- **Sen yokken çalışır.** İşleri sıraya koyup `anka work` çalıştır: yalnızca
  testleri geçen değişiklikler uygulanır. İşler yan yana yürüyebilir, ucuz model
  başaramazsa daha güçlüsü devralabilir.
- **İşi paylaştırır.** En çok dört alt ajan, projenin kopyaları üzerinde aynı anda çalışır;
  sonuçlar projene sen onaylayınca girer.
- **Kendi penceresi var.** `anka desktop` projeleri, konuşmaları, değişiklikleri ve belirtimleri
  bir uygulamada gösterir; oradan ister, izin verir, geri alırsın.
- **Yaptığı sayfaya bakar.** Değiştirdiği web sayfasını açar, neyin bozuk olduğunu görür ve düzeltir.
- **Eklenti alır.** `anka plugin add sahip/depo` komutlar, beceriler ve ajanlar getirir.
- **Ekranda gösterir.** `anka screen --open`, süren planı, görev kuyruğunu, belirtimleri ve
  değişiklikleri gösteren yerel bir sayfa açar.
- **GitHub sorunlarını çözer.** `anka issue 12` ya da bir etiket, test edilmiş bir
  pull request açar. `anka ci`, GitHub'da başarısız olan denetimleri düzeltir.
  `anka review` bir pull request'i inceler.
- **Siz yazarken test eder.** `anka watch`, her kayıttan sonra etkilenen testleri çalıştırır ve
  başarısız olanı düzeltmeyi önerir.
- **Kodda yolunu bulur.** Kod haritası neyin nerede tanımlanıp kullanıldığını gösterir;
  Anka bir düzenlemeden sonra değiştirdiği şeyin kullanıldığı yerlere de bakar.
- **Seçtiğin modeli kullanır.** Anthropic, OpenAI, Gemini, DeepSeek, OpenRouter
  Ollama ile kendi bilgisayarındaki bir model ya da OpenAI protokolünü konuşan
  herhangi bir sunucu. Sınırı dolunca seçtiğin başka modeller devralabilir.
- **Resimlere ve PDF'lere bakar.** Terminale sürükle ya da `Ctrl+V` yap.
- **Webde arar.** Stack Overflow kurulumsuz, bütün web bir anahtarla.
- **Yeni araçlar öğrenir.** MCP sunucuları bağla; Anka kullanmadan önce sorar.
- **Kurallarına uyar.** Her değişiklikten sonra linter, her adımda kendi komutların
  ve bir metin dosyasında tarif ettiğin beceriler ile ajanlar.
- **Ölçülebilir.** `anka bench` hangi modelin sana yettiğini gösterir, Anka'yı başka
  ajanlarla karşılaştırır.
- **VS Code'da çalışır.** [Eklenti](editors/vscode), sorup sürdürmek için bir panel açar ve test
  edilen her değişikliği fark olarak gösterir.
- **Betiklere uyar.** `anka run --json` yama ve test sonucuyla yanıt verir.
- **Senin dilini konuşur.** Konsol on bir dilde; `/language` ile değiştirirsin.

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
| `/undo` · `/rewind` | Son isteği geri alır ya da daha geriye döner |
| `/remember` | Sonraki konuşmalar için not alır |
| `/model` · `/theme` | Modeli, renkleri ve maskotu seçer |
| `/help` | Geri kalan her şeyi gösterir |

Köşedeki küçük anka kuşu o an ne yapıldığını gösterir.

![Maskotun hâlleri: boşta, düşünüyor, okuyor, arıyor, yazıyor, çalıştırıyor, planlıyor, bekliyor, mutlu, üzgün](docs/assets/moods.png)

## Belgeler

Ayrıntılı belgeler İngilizcedir.

- [Kullanım kılavuzu](docs/usage.md): komutlar, tuşlar, gözetimsiz çalışma, ayarlar, API
- [Mimari](docs/architecture.md) ve [bilinen sınırlar](docs/limits.md)
- [Güvenlik](SECURITY.md) · [Katkı](CONTRIBUTING.md) · [Değişiklikler](CHANGELOG.md)

Anka Code daha genç: 0.28 bir alfa sürümü. Sürüm kontrolündeki projelerde kullan ve
değişiklikleri yayına almadan önce oku.

## Lisans

[MIT](LICENSE)
