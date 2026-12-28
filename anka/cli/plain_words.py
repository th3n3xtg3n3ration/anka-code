# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Plain sentences about sources, memory, rules, skills, the overview and guidance.

In English and Turkish, and understood without a model. A sentence that matches one of these
patterns runs its console command at once (the commands that change something ask first); any
other request goes on as before. A path or an address must really look like one, and a rule
name must be one word, so near misses such as "add a folder for tests" stay normal requests.
"""

import re
from typing import List, Optional, Tuple

from anka.cli import everyday_words

END = r"[\s?.!]*"
COLON = r":?\s*"
PATH_LIKE = re.compile(r"^(?:/|~|\.{1,2}/|[A-Za-z]:[\\/]|\\\\)\S")
ADDRESS = r"(https?://\S+)"
MAY = re.compile(
    r"sign|signed|giriş|oturum|log in|login|log me|hangi siteler|anka|stop|durdur|bırak|simulator|simülatör|folder|klas[öo]r|page|sayf|source|kaynak|remember|hatırla|know|biliyor|hakk[ıi]m|forget|"
    r"todo|fixme|xxx|proposal|öneri|every-|skip|atla|task-|after|sonra|look for|folder|klas[öo]r|page|sayf|source|kaynak|remember|hatırla|know|biliyor|hakk[ıi]m|forget"
    r"|unut|rule|kural|skill|beceri|overview|genel bak|guidance|yönerge|projects|projelerim|"
    r"bütün|tüm|search|ara|\bbug\b|hata|chang|new|değişti|yeni|setting|ayar|model|kiro|feedback"
    r"|geri bildirim|\blog\b|günlü[kğ]|plugin|eklenti|tool servers?|araç sunucu|web servis|web service"
    r"|audit|denetim|company|şirket"
    r"|summari|özet|save|kaydet|picture|resim|tidy|toparla"
    r"|diff|konuşma|conversation|isteğ|request|approve|onayla|değişikliği|shared|paylaşılan"
    r"|accept|kabul|build|derleme|sessions?|oturum|açık"
    r"|fast|hızl|cevap|yanıt|answer|reply|choose|pick|select"
    r"|seç|stronger|güçlü|decision|karar|cloud|bulut|çalıştır|run this|places|yerlerim"
    r"|listen|dinle|speak|konuş|sesli|sesle|reading|read the answers|oku|okumay|dinleme|durdur"
    r"|full[ -]?screen|tam ekran|learn|öğren|\bdo\b|işini|için|icin"
    r"|sync|eşitle|stages|aşama"
    r"|slack|discord|telegram|teams|sohbet|bağla|bekleyen|chats?\b|waits?\b"
    r"|news|haber|quiet|sessiz|messages?\b|mesaj"
    r"|stop job|show the result|numaralı|bulut işlerim|by yourself|sormadan|burada kullan|use job"
    r"|\bsite\b|siteyi|sitemi|button|buton|düğme|dugme"
    r"|label|etiket|knowledge|bilgi bankas|add-?ons?|packages?|again|yeniden|smart home|akıllı ev|e-?mail|\bmail\b|e-?posta|google drive|documents|belgelerim"
    r"|job|iş|stop|log|publish|yayınla|sayfa|kopya|remove the copy|sil\b|burada dur|devam et",
    re.IGNORECASE,
)

WEBCALL = re.compile(
    rf"(?:let|allow|enable) (?:other |a |the )?(?:web )?services? (?:start|call)\w* (?:work|tasks?|requests?)(?: here)?"
    rf"|call this project from (?:a |another )?web service"
    rf"|bu projeyi (?:bir |başka bir )?web servis\w*(?: \S+)? çağır\w*"
    rf"|web servis\w* (?:burada |bu projede )?(?:iş|görev) başlat\w*"
    rf"{END}",
    re.IGNORECASE,
)

SOURCE_ADD = re.compile(
    r"(?:add|include) (?:this |the )?(?:folder|(?:web )?page)(?: as a source)?"
    rf"{COLON}(\S.*)|(?:bu )?klas[öo]r[üu](?: kaynak olarak)? ekle{COLON}(\S.*)"
    rf"|(?:bu )?(?:sayfayı|sayfayi|sayfa)(?: kaynak olarak)? ekle{COLON}(\S.*)",
    re.IGNORECASE,
)
SOURCE_FIND = re.compile(
    rf"search (?:my|the) sources(?: for| about)?{COLON}(.*)|"
    rf"(?:kaynaklarımda|kaynaklarda) (?:ara|arat)\w*{COLON}(.*)",
    re.IGNORECASE,
)
ABOUT_ME = re.compile(
    r"what do you (?:remember|know) about me|(?:benim )?hakk[ıi]mda ne (?:hatırlıyor|biliyor)sun"
    r"|beni(?: hakkında)? ne (?:hatırlıyor|biliyor)sun",
    re.IGNORECASE,
)
FORGET = re.compile(rf"forget (?:that|it|this){COLON}(.*)|(?:bunu|şunu|onu) unut{COLON}(.*)", re.I)
REMEMBER_ALL = re.compile(
    rf"remember this for all my projects{COLON}(\S.*)|"
    rf"bunu (?:tüm|bütün) projelerim(?:de|için) hatırla{COLON}(\S.*)",
    re.IGNORECASE,
)
RULE = re.compile(r"load the rule ([\w.-]+)|([\w.-]+) kuralını yükle", re.IGNORECASE)
# Looks for marked lines on a timer, and the proposals they make (anka/cli/look.py).
# A repeated task: leave out dates (YYYY-MM-DD), or start it again when it was paused after failures.
SKIP_EN = re.compile(r"skip ((?:\d{4}-\d{2}-\d{2}[ ,]*)+?) (?:for|of) (every-[0-9a-f]+)", re.I)
SKIP_TR = re.compile(
    r"(every-[0-9a-f]+) için ((?:\d{4}-\d{2}-\d{2}[ ,]*)+?) (?:tarihlerini|tarihini|günlerini|gününü) atla",
    re.I,
)
# A task that waits for another one: "<task> after task-…", or "task-…'den sonra <task>".
AFTER_EN = re.compile(r"(.+?) after (task-[0-9a-f]{10})", re.I)
AFTER_TR = re.compile(r"(task-[0-9a-f]{10})['’]?(?:den|dan|ten|tan) sonra (.+)", re.I)
COMMIT_EN = re.compile(r"commit (task-[0-9a-f]{10})", re.I)
COMMIT_TR = re.compile(r"(task-[0-9a-f]{10})['’]?[ıiuü]?\s*commit['’]?(?:le|la)", re.I)
RESUME_EN = re.compile(r"resume (every-[0-9a-f]+)", re.I)
RESUME_TR = re.compile(r"(every-[0-9a-f]+) (?:yeniden başlat|tekrar başlat)", re.I)
LOOK_EN = re.compile(
    r"(?:look for|find) (?:todo|fixme|xxx)(?: lines| marks)? every day in (.+)", re.I
)
LOOK_TR = re.compile(
    r"her gün (.+?) (?:içindeki )?(?:todo|fixme|xxx) (?:satırlarına|satırlarını|işaretlerine) bak",
    re.I,
)
PROPOSALS = re.compile(
    r"(?:show|list) (?:my )?proposals|(?:önerilerimi|önerileri) (?:göster|listele)", re.I
)
START_PROPOSAL = re.compile(r"start proposal (\d+)|öneri (\d+)\S* başlat", re.I)
# "Review new pull requests by yourself": starts the watch of `/when reviews`, which asks itself.
PR_REVIEWS = re.compile(
    r"review (?:the )?new (?:pull requests?|prs?) (?:by yourself|yourself|on your own)"
    r"|yeni (?:açılan )?(?:pull request|pr)['’]?\w* (?:kendin|kendi kendine) (?:incele|kontrol et)",
    re.IGNORECASE,
)
PLUGIN_BROWSE = re.compile(
    r"show me (?:the )?plugins (?:i|you) can install|(?:which|what) plugins can i install"
    r"|list (?:the )?plugins (?:i|you) can install|hangi eklentileri kurabilirim"
    r"|kurabileceğim eklentileri göster|eklenebilecek eklentileri göster",
    re.IGNORECASE,
)
PLUGIN_ALLOW = re.compile(
    r"(?:turn on|allow) the (?:servers|hooks|servers and hooks|hooks and servers) of (?:the )?plugin ([A-Za-z0-9_-]{1,32})"
    r"|(?:turn on|allow) (?:the )?plugin ([A-Za-z0-9_-]{1,32})(?:'s|’s)? (?:servers and hooks|hooks and servers|servers|hooks)"
    r"|([A-Za-z0-9_-]{1,32}) eklentisinin (?:sunucularını|sunucu ve kancalarını|sunucularını ve kancalarını|kancalarını ve sunucularını|kancalarını|sunucularını) aç",
    re.IGNORECASE,
)
PLUGIN_CATALOG = re.compile(
    r"add this list of plugins:? (\S.*)|bu eklenti listesini ekle:? (\S.*)", re.IGNORECASE
)
TOOL_SERVERS = re.compile(
    r"which tool servers (?:run|are running)|list (?:the )?tool servers"
    r"|hangi araç sunucuları çalışıyor|araç sunucularını listele",
    re.IGNORECASE,
)
# Known servers that a sentence names (anka/agent/mcp_known.py): the smart home takes the user's own
# address from the same sentence; mail and documents are Google's servers, with a sign-in.
KNOWN_CONNECT = (
    (
        re.compile(r"connect my smart home|set up my smart home|akıllı ev\w* bağla", re.I),
        "homeassistant",
    ),
    (re.compile(r"connect my (?:e-?mail|mail|gmail)|e-?postam\w* bağla", re.I), "gmail"),
    (
        re.compile(
            r"connect my (?:documents|document store|google drive)|belgelerim\w* bağla", re.I
        ),
        "gdrive",
    ),
)
HTTP_ADDRESS = re.compile(r"https?://\S+")
CHECK_ADDONS = re.compile(
    r"check my add-?ons|check my packages|add-?ons? (?:are|is) (?:safe|checked)"
    r"|eklentilerimi denetle|eklentilerimi kontrol et|paketlerimi denetle",
    re.IGNORECASE,
)
# Signing in to other sites (anka/agent/sign_in.py): the user's own words, in English and Turkish.
# A site is an address or a name such as example.com; the group named url or tr holds it.
SIGN_SITE = r"https?://\S+|[a-z0-9][a-z0-9.-]*\.[a-z]{2,}(?:/\S*)?"
# Turkish puts the site in the dative: "example.com'a giriş yap", "example.com sitesine giriş yap".
SIGN_TR = r"['’]?(?:[ae]|ye|ya|a|e|sine|sini)?"
SIGN_IN = re.compile(
    rf"(?:sign in to|sign me in to|log in to|login to)\s+(?P<url>{SIGN_SITE})"
    rf"|(?P<tr>{SIGN_SITE}){SIGN_TR}\s+(?:sitesine\s+|siteye\s+)?giriş\s+yap",
    re.IGNORECASE,
)
SIGN_DONE = re.compile(
    rf"(?:i am signed in to|i'm signed in to|i have signed in to|signed in to)\s+(?P<url>{SIGN_SITE})"
    rf"|(?P<tr>{SIGN_SITE}){SIGN_TR}\s+(?:sitesine\s+|siteye\s+)?giriş\s+yaptım",
    re.IGNORECASE,
)
SIGN_FORGET = re.compile(
    rf"(?:sign me out of|forget the sign-in of|forget the session of|log me out of)\s+(?P<url>{SIGN_SITE})"
    rf"|(?P<tr>{SIGN_SITE})\s+oturumunu\s+unut",
    re.IGNORECASE,
)
SIGN_USE = re.compile(
    rf"use my sign-in (?:at|of|for|to) (?P<url>{SIGN_SITE}) in this conversation"
    rf"|bu konuşmada (?P<tr>{SIGN_SITE})(?:'?[a-zçğıöşü]*)? (?:girişimi|oturumumu) kullan",
    re.IGNORECASE,
)
# Model providers: OpenRouter by a browser sign-in, Google Cloud and AWS only by the commands to run.
PROVIDER_SIGN_IN = re.compile(
    r"(?:sign in to|sign me in to|log in to|login to)\s+(?P<name>openrouter|google cloud|aws|amazon bedrock)"
    rf"|(?P<tr>openrouter|google cloud|aws){SIGN_TR}\s+giriş\s+yap",
    re.IGNORECASE,
)
PROVIDER_ACTIONS = {
    "openrouter": "sign_in_openrouter",
    "google cloud": "cloud_help_vertex",
    "aws": "cloud_help_bedrock",
    "amazon bedrock": "cloud_help_bedrock",
}
SIGN_LIST = re.compile(
    r"which sites am i signed in to|list (?:my )?sign-ins|what sign-ins do i have"
    r"|hangi sitelerde (?:oturumum açık|giriş yaptım)",
    re.IGNORECASE,
)

# The desktop (anka/agent/desk.py): let Anka use a program, or stop; the program is named by the user.
DESK_USE = re.compile(
    r"let anka use (?P<name>.+)|anka (?P<tr>.+?) (?:programını|uygulamasını) kullanabilsin",
    re.IGNORECASE,
)
# The start entry of the window (anka/desktop/start.py): an icon in the menu, after a yes.
DESK_ENTRY = re.compile(
    r"install the anka window|add (?:an? )?anka (?:desktop )?(?:icon|start entry)"
    r"|anka penceresini kur|anka masaüstünü kur|anka masaüstü(?:nü)? (?:simgesi|başlatıcısı) (?:ekle|kur)",
    re.IGNORECASE,
)
# The anka:// links of this system (anka/cli/link_install.py): install or take back, after a yes.
LINK_SETUP = re.compile(
    r"(?:open|handle) anka (?:links|:// links) (?:with|in) anka"
    r"|anka(?:://)? (?:bağlantılarını|linklerini|linkleri) anka (?:açsın|aç|açabilsin)"
    r"|(?:take back|remove) the anka links|anka bağlantılarını (?:kaldır|geri al)",
    re.IGNORECASE,
)
# Outside programs (anka/api/pairing.py): pair one, list them, remove one, or stop the local API.
PAIR_NEW = re.compile(
    r"let my (?P<app>.+?) app answer questions|pair (?:a |an )?program (?:called|named) (?P<name>.+)"
    r"|(?P<tr>.+?) programını eşleştir",
    re.IGNORECASE,
)
PAIR_LIST = re.compile(
    r"which programs are paired|hangi programlar eşleşti|eşleştirilmiş programlar(?:ı)? (?:neler|hangileri)",
    re.IGNORECASE,
)
PAIR_REMOVE = re.compile(
    r"remove the program (?P<name>.+)|(?P<tr>.+?) programının eşleştirmesini kaldır",
    re.IGNORECASE,
)
PAIR_STOP = re.compile(
    r"stop the pairing(?: server)?|eşleştirmeyi durdur",
    re.IGNORECASE,
)
DESK_STOP = re.compile(
    r"stop anka'?s (?:desktop|mouse)|stop (?:anka )?using the desktop|stop anka|stop the desktop"
    r"|masaüstünü kullanmayı bırak|anka'?nın masaüstü(?:nü)? durdur|masaüstünü durdur",
    re.IGNORECASE,
)

# The iPhone simulator (anka/agent/ios_sim.py): run, picture, and the taps it cannot do.
PHONE_PAGE = re.compile(
    r"(?:i want to )?write from my phone|(?:i want to )?write from the phone"
    r"|(?:connect|show) (?:my |the )?phone(?: page)?|telefonumu bağla|telefonu bağla"
    r"|telefon sayfasını göster|telefonumdan yazmak istiyorum|telefondan yazmak istiyorum"
    r"|telefondan yaz",
    re.IGNORECASE,
)
PHONE_PAGE_STOP = re.compile(
    r"stop (?:the |my )?phone(?: page)?|telefonu kapat|telefon sayfasını kapat|telefonu durdur",
    re.IGNORECASE,
)
SIM_RUN = re.compile(
    r"(?:run|start|open|launch|show) (?:my |the )?(?:iphone |ios )?app(?: in| on| with)? (?:the )?"
    r"(?:iphone )?simulator|(?:iphone )?uygulamamı simülatörde (?:çalıştır|aç|göster)",
    re.IGNORECASE,
)
SIM_PICTURE = re.compile(
    r"(?:take a )?(?:picture|screenshot) of (?:the )?simulator"
    r"|simülatörün (?:resmini|ekran görüntüsünü) (?:al|çek)",
    re.IGNORECASE,
)
SKILL = re.compile(rf"add this skill{COLON}(\S.*)|bu beceriyi ekle{COLON}(\S.*)", re.IGNORECASE)
# A page made again from the project files that changed; see answer_page.changed_since.
PAGE_AGAIN = re.compile(
    r"(?:draw|redraw|make) (?:the |this |that |my )?page again|(?:bu |şu |son |o )?sayfay[ıi] yeniden çiz",
    re.IGNORECASE,
)
# The page of this conversation, made for something to click; see anka/agent/answer_page.py.
PAGE_OPEN = re.compile(
    r"open (?:the |this |my |that )?(?:last )?page|show (?:me )?(?:the |this |that )?page again"
    r"|(?:bu |şu |son |o )?sayfay[ıi] aç",
    re.IGNORECASE,
)
# The pages, panels and commands of plugins (/views); a panel or command is named by its plugin:name.
VIEWS_LIST = re.compile(
    r"(?:show|list) (?:the |my )?plugin (?:pages|panels|commands|views)"
    r"|eklenti\w* (?:sayfa|panel|komut|görünüm)\w* (?:listele|göster)\w*",
    re.IGNORECASE,
)
VIEWS_OPEN = re.compile(r"open (?:the )?plugin page (\S+)|eklenti sayfa\w* aç (\S+)", re.IGNORECASE)
VIEWS_PANEL = re.compile(
    r"show (?:the )?plugin panel (\S+)|eklenti panel\w* göster (\S+)", re.IGNORECASE
)
VIEWS_RUN = re.compile(
    r"put (?:the )?plugin command (\S+) in (?:the )?box|eklenti komut\w* (\S+) kutuya (?:koy|yaz)\w*",
    re.IGNORECASE,
)
OVERVIEW = re.compile(r"write (?:a |the )?project overview|proje genel bak\w+ yaz", re.IGNORECASE)
GUIDANCE = re.compile(
    rf"use the guidance at {ADDRESS}|(?:şu )?{ADDRESS} (?:adresindeki|adresteki) yönergeyi kullan"
    rf"|şu adresteki yönergeyi kullan{COLON}{ADDRESS}",
    re.IGNORECASE,
)

# The chat on the whole screen (/full); not the window or a picture, which are made full screen otherwise.
# A paid knowledge base of one of the user's tool servers, and stopping it.
KNOWLEDGE_USE = re.compile(
    r"use the knowledge base (\S+) for this project|bu projede (\S+) bilgi bankas\w* kullan",
    re.IGNORECASE,
)
KNOWLEDGE_STOP = re.compile(
    r"stop using the knowledge base|bilgi bankas\w* kullanmay\w* b\w*rak", re.IGNORECASE
)
# Notes and skills to a folder of the user's: a path after "with", or the folder of the settings.
AGAIN_CONNECT = re.compile(r"connect (\S+) again|(\S+) yeniden bağla", re.IGNORECASE)
SYNC_SETTINGS = re.compile(
    r"sync my settings too|sync my notes and settings|ayarlarımı da eşitle|notlarımı ve ayarlarımı eşitle",
    re.IGNORECASE,
)
SYNC = re.compile(
    r"sync my notes(?: and skills)?(?: (?:with|to) (\S.*))?|"
    r"notlarımı(?: ve becerilerimi)? (\S.*?) ile eşitle",
    re.IGNORECASE,
)
# Stages: the words after the colon are the job; with none, the plan of STAGES.md runs.
STAGES_RUN = re.compile(
    rf"do this in stages{COLON}(.*)|bunu aşama aşama yap{COLON}(.*)", re.IGNORECASE
)
FULL_SCREEN = re.compile(
    r"(?:show|open|start)?\s*(?:the )?(?:chat )?full[ -]?screen(?: chat| mode| view)?"
    r"|(?:konuşmayı |sohbeti )?tam ekran(?:da)?(?: (?:göster|aç))?",
    re.IGNORECASE,
)

VERSION = r"v?(\d+\.\d+(?:\.\d+)?)"
# The audit log and the rules in use: a whole sentence only, so a request about the code stays one.
AUDIT = re.compile(
    r"show the audit log|check the audit log|denetim kaydını (?:göster|kontrol et)"
    r"|denetim kaydına bak",
    re.IGNORECASE,
)
COMPANY = re.compile(
    r"which (?:company |computer )?rules apply|show (?:the )?(?:company|computer) rules"
    r"|hangi (?:şirket |bilgisayar )?kurallar\w* geçerli|(?:şirket|bilgisayar) kurallarını göster",
    re.IGNORECASE,
)
# Anka's own setup. Each names a thing of Anka, so that a request about the project's code
# ("report the bug in cart.py", "which model is best for Python") stays a request.
SETUP = [
    (
        r"(?:write|make|prepare|create) (?:a |the )?bug report(?: for (?:this|anka))?"
        r"|prepare a report to attach to my bug|hata (?:raporu|bildirimi)(?: için rapor)? hazırla",
        "bug_report",
        "",
    ),
    (
        rf"(?:what changed|what is new|what's new) in (?:anka |version |release )*{VERSION}"
        rf"|{VERSION} sürümünde (?:neler|ne) (?:değişti|var|yeni)",
        "changes",
        None,
    ),
    (
        r"(?:what changed|what is new|what's new) in (?:the (?:last|latest|new) release|anka)"
        r"|(?:son|yeni) sürümde (?:neler|ne) (?:değişti|var|yeni)|anka'?da yeni ne var",
        "changes",
        "",
    ),
    (
        r"which of my (?:saved )?settings (?:have an old default|are (?:old|outdated))"
        r"|are any of my settings outdated|ayarlarımdan eski varsayılan kalan var mı"
        r"|hangi ayarlarım eski(?:miş)?",
        "outdated",
        "",
    ),
    (
        r"(?:which|what) models can i (?:choose|use|pick)(?: from)?"
        r"|(?:list|show)(?: me)? the models(?: i can (?:choose|use))?"
        r"|hangi modelleri (?:seçebilirim|kullanabilirim)|modelleri (?:listele|göster)",
        "models",
        "",
    ),
    (
        r"(?:take over|import|bring(?: over)?) my kiro (?:settings|agents|servers)"
        r"(?: and (?:settings|agents|servers))?(?: over)?|kiro ayarlarımı (?:al|aktar|taşı)",
        "kiro_import",
        "",
    ),
    (
        r"(?:send )?feedback(?: to the makers)?: *(\S.*)|tell the makers(?: that)?:? (\S.*)"
        r"|(?:yapımcılara )?geri bildirim(?: gönder)?: *(\S.*)",
        "feedback",
        None,
    ),
    (
        r"(?:answer|reply|respond) (?:faster|more quickly)"
        r"|(?:make|give me) (?:the )?(?:answers?|replies) faster|faster answers?(?: please)?"
        r"|(?:turn on|switch on|use) fast mode"
        r"|daha hızlı (?:cevap|yanıt) ver|(?:cevapları|yanıtları) hızlandır"
        r"|hızlı (?:kipi|modu) (?:aç|kullan)",
        "faster_answers",
        "fast",
    ),
    (
        r"(?:choose|pick|select) (?:a |the )?model for me"
        r"|(?:benim için|bana) (?:bir )?model seç(?:er misin)?|modeli (?:benim yerime|sen) seç",
        "model_auto",
        "",
    ),
    (
        r"which (?:stronger )?model (?:is|gets) asked (?:for|about) hard (?:decisions|questions)"
        r"|which stronger model (?:is|gets) asked|which stronger model is used"
        r"|hangi daha güçlü model soruluyor|zor kararlarda hangi model soruluyor",
        "stronger_show",
        "models.stronger",
    ),
    (r"write more to the log|günlüğe daha (?:fazla|çok) yaz", "setting", "log_detail info"),
    (
        r"(?:log less|write less to the log)(?:, only the errors)?|günlüğe daha az yaz"
        r"|günlüğe (?:sadece|yalnızca) hataları yaz",
        "setting",
        "log_detail errors",
    ),
]
# Chat: the same commands as the slash forms. Summaries, saves and tidying change the chat or a
# file, so they ask first (the actions say which); a file name must look like one of ours.
CHAT = [
    (r"summari[sz]e (?:from )?here|buradan özetle", "summarize_from", ""),
    (
        r"summari[sz]e from the request about (\S.*)|(\S.*?) hakkındaki istekten özetle",
        "summarize_about",
        None,
    ),
    (
        r"save this conversation(?: to a file)?|bu konuşmayı (?:bir )?dosyaya kaydet",
        "save_chat",
        "",
    ),
    (
        r"open the conversation file (\S+\.json)|(\S+\.json) konuşma dosyasını aç",
        "open_chat",
        None,
    ),
    (r"copy the answer as a picture|yanıtı resim olarak kopyala", "copy_picture", ""),
    (r"tidy up my request|isteğimi toparla", "tidy_request", ""),
    (r"show the changes in my diff tool|değişiklikleri diff aracımda göster", "diff_tool", ""),
    # Chat apps: the names of the app are the argument; the file and the question stay with /chat.
    (
        r"send (\S+) to me on (slack|discord|telegram)|(\S+?)'\S* (slack|discord|telegram)'\S* bana gönder",
        "chat_send",
        None,
    ),
    (
        r"set up (slack|discord|telegram|teams)|(slack|discord|telegram|teams)(?:'\S*)? bağla",
        "chat_setup",
        None,
    ),
    (r"connect (slack|discord|telegram|teams)", "chat_setup", None),
    (r"show what waits from chats|sohbetten bekleyenleri göster", "chat_pending", ""),
    (
        r"keep listening(?: to the chats| to messages)?|sohbetleri dinlemeye devam et|mesajları dinlemeye devam et",
        "chat_listen",
        "",
    ),
    (
        # Plain "stop listening" is the voice's (its rule is above); the chats say which.
        r"stop listening to (?:the )?(?:chats|messages)|sohbetleri dinlemeyi durdur|mesajları dinlemeyi durdur",
        "chat_stop",
        "",
    ),
    (r"chat status|how are the chats|sohbetlerin durumu", "chat_status", ""),
    (
        r"send the news to the (slack|discord) channel (\S+)|haberleri (slack|discord)'?\S* (\S+) kanalına gönder",
        "chat_news",
        None,
    ),
    (r"send the news to me|haberleri bana gönder", "chat_news_me", ""),
    (
        r"no messages between (\d{1,2}) and (\d{1,2})|(\d{1,2}) ile (\d{1,2}) arası mesaj atma",
        "chat_quiet",
        None,
    ),
    (r"messages at any time|her zaman mesaj atabilirsin|quiet hours off", "chat_quiet_off", ""),
    (
        r"which messages are waiting\??|are there messages waiting\??|bekleyen mesajlar var mı\??|bekleyen mesajlar",
        "chat_waiting",
        "",
    ),
    (
        r"throw away the waiting messages|throw the waiting messages away|bekleyen mesajları at|bekleyen mesajları sil",
        "chat_drop",
        "",
    ),
    (
        r"(?:which|what) (?:sessions|conversations) are open(?: now)?"
        r"|hangi (?:oturumlar|konuşmalar) açık|açık (?:oturumları|konuşmaları) göster",
        "sessions_list",
        "",
    ),
]
# Talk between open conversations: "ask the tests session why login fails", "testler oturumuna sor: ...".
# The name and the text are kept apart by " :: " (the command takes it that way too).
SESSION_TALK = [
    # One question to every open conversation: the user's own words are the yes, asked once with the count.
    (
        re.compile(r"send (?:this|the following) to all open conversations[:\s]+(\S.*)", re.I),
        "session_all",
        "all",
    ),
    (
        re.compile(r"bunu açık (?:konuşmaların|oturumların) hepsine gönder[:\s]+(\S.*)", re.I),
        "session_all",
        "all",
    ),
    # This conversation carried on in a chat app (anka/conversation/handover.py): a yes is asked there.
    (re.compile(r"go on with this conversation in (telegram)", re.I), "chat_handover", "start"),
    (
        re.compile(r"bu konuşmaya (telegram)['’]?(?:dan|den|da|de)? devam et", re.I),
        "chat_handover",
        "start",
    ),
    (re.compile(r"stop here|burada dur", re.I), "chat_handover_stop", "stop"),
    # Another conversation for this work: "hand this to another conversation" carries the last
    # request and what was done so far there; "ayrı bir konuşmada yap: ..." starts the words given.
    (
        re.compile(
            r"(?:bu |şu )?(?:işi |bunu )?(?:başka|öbür|ayrı|farklı) bir (?:konuşmaya|oturuma) (?:ver|devret|aktar)",
            re.I,
        ),
        "session_start",
        "carry",
    ),
    (
        re.compile(
            r"(?:hand|give|pass|move) (?:this|it|that)(?: work| task)? (?:over )?to another (?:conversation|session)",
            re.I,
        ),
        "session_start",
        "carry",
    ),
    (
        re.compile(
            r"(?:bu |şu )?(?:işi |bunu )?(?:başka|öbür|ayrı|farklı) bir (?:konuşmada|oturumda) (?:yap|çalıştır|hallet)[:\s]+(\S.*)",
            re.I,
        ),
        "session_start",
        "start",
    ),
    (
        re.compile(
            r"(?:do|handle|run) (?:this|it|that) in (?:a )?(?:separate|another|different) (?:conversation|session)[:\s]+(\S.*)",
            re.I,
        ),
        "session_start",
        "start",
    ),
    # A new conversation that starts with its first request: "start a new conversation: ...".
    (
        re.compile(
            r"(?:start|open) a new conversation[:\s]+(\S.*)|yeni (?:bir )?konuşma (?:aç|başlat)[:\s]+(\S.*)",
            re.I,
        ),
        "new",
        "words",
    ),
    # Background sessions: the work is the rest of the sentence; its name is its first words.
    (
        re.compile(
            r"start a (?:session|background session) (?:that |to |for |which )?(\S.*)", re.I
        ),
        "session_start",
        "start",
    ),
    (re.compile(r"(\S.*?) bir oturum başlat", re.I), "session_start", "start"),
    (re.compile(r"(?:bir )?oturum başlat[:\s]+(\S.*)", re.I), "session_start", "start"),
    (re.compile(r"stop the (.+?) session", re.I), "session_stop", "stop"),
    (re.compile(r"(\S.*?) oturumunu durdur", re.I), "session_stop", "stop"),
    (re.compile(r"rename the (.+?) session to (\S.*)", re.I), "session_rename", "rename"),
    (re.compile(r"(\S.*?) oturumunun adını (\S.*?) yap", re.I), "session_rename", "rename"),
    (re.compile(r"ask the (.+?) session (\S.*)", re.I), "session_ask", "ask"),
    (re.compile(r"(\S.*?) oturumuna sor[:\s]+(\S.*)", re.I), "session_ask", "ask"),
    (
        re.compile(r"give the (.+?) session (?:this|the|these) work[:\s]+(\S.*)", re.I),
        "session_give",
        "give",
    ),
    (
        re.compile(
            r"(\S.*?) oturumuna (?:şu|bu) işi ver[:\s]+(\S.*)|(\S.*?) oturumuna işi ver[:\s]+(\S.*)",
            re.I,
        ),
        "session_give",
        "give",
    ),
]
SETUP_RULES = [(re.compile(pattern, re.I), name, value) for pattern, name, value in SETUP]
CHAT_RULES = [(re.compile(pattern, re.I), name, value) for pattern, name, value in CHAT]
# The site check (anka/agent/site_check.py): test the site, press its buttons, or only start its server.
SITE_RULES = [
    # The page use_page keeps open: a sentence closes it, in either language.
    (
        re.compile(
            rf"close (?:the |this |that )?page|(?:şu |bu )?sayfayı kapat(?:sana|ın|ıver)?{END}",
            re.I,
        ),
        "page_close",
        "",
    ),
    # The forms too: the sentence names the sending, and the check asks once more what is sent.
    (
        re.compile(
            r"(?:test|try|check|press)\b.*\bsite\b.*\bsend\b.*\bforms?\b.*"
            r"|(?:siteyi|sitemi) (?:dene|test et)\b.*\bform\w*\b.*\b(?:gönder|yolla)\w*.*",
            re.I,
        ),
        "site_forms",
        "",
    ),
    (
        re.compile(
            r"(?:test|try) (?:out )?(?:the |my |this )?(?:web ?)?site|(?:press|click|try) (?:the |all )?buttons(?: on (?:the |my )?site)?"
            r"|(?:siteyi|sitemi) (?:dene|test et)|düğmelere bas(?: dene)?|butonlara bas(?: dene)?",
            re.I,
        ),
        "site_check",
        "",
    ),
    (
        re.compile(r"start (?:the |my )?site|(?:siteyi|sitemi) başlat", re.I),
        "site_start",
        "",
    ),
]
# Voice on this computer (see anka/voice): the recording starts and stops by these words too, and
# reading aloud is switched or stopped. "Read the file aloud.txt" is a request, not one of these.
VOICE_RULES = [
    (
        re.compile(
            r"listen to me|i want to (?:speak|talk)(?: instead of typing)?|beni dinle"
            r"|(?:sesle|sesli) yaz(?:mak istiyorum)?|(?:sesli )?konuşmak istiyorum|sesimi dinle",
            re.I,
        ),
        "voice_start",
        "",
    ),
    (
        re.compile(r"stop listening|dinlemeyi durdur|dinlemeyi bırak|dinlemeyi kes", re.I),
        "voice_stop",
        "",
    ),
    (
        re.compile(
            r"read the answers aloud|read answers aloud|cevapları sesli oku|yanıtları sesli oku",
            re.I,
        ),
        "voice_speak",
        "on",
    ),
    (
        re.compile(
            r"don'?t read the answers aloud|stop reading the answers aloud"
            r"|cevapları sesli okuma|yanıtları sesli okuma",
            re.I,
        ),
        "voice_speak",
        "off",
    ),
    (
        re.compile(r"stop reading|okumayı kes|okumayı durdur|sesli okumayı durdur", re.I),
        "voice_hush",
        "",
    ),
]
COMPANY_RULES = re.compile(
    r"(?:show (?:me )?|what are )?(?:the |our |my )?company(?:'s)? rules"
    r"|which company rules (?:hold|apply|are in use)"
    r"|(?:şirket kuralları|şirketin kuralları|şirket kurallarını)(?: neler| nedir| ne| göster)?",
    re.IGNORECASE,
)
ANSWER_PICTURE = re.compile(
    r"save (?:the|your) (?:last )?(?:answer|reply) as (?:a |an )?(?:picture|image)"
    r"|(?:son )?(?:cevabı|yanıtı|cevabını|yanıtını) resim olarak kaydet",
    re.IGNORECASE,
)


# A web page task: "learn this as NAME: steps" and "do NAME for WORD" (Turkish: "bunu NAME olarak
# öğren: steps", "NAME için WORD yap"). The name of a "do" must be a recipe that exists.
SITE_NAME = r"[a-z0-9][a-z0-9_-]{0,63}"
SITE_LEARN = re.compile(
    rf"(?:learn this as|learn as|bunu)\s+{SITE_NAME}(?:\s+olarak\s+öğren)?\s*:\s*.+",
    re.IGNORECASE | re.DOTALL,
)
SITE_DO = re.compile(
    rf"(?:do|run)\s+({SITE_NAME})\s+for\s+.+|({SITE_NAME})\s+(?:işini\s+.+?\s+(?:için|icin)\s+yap|(?:için|icin)\s+.+?\s+yap)",
    re.IGNORECASE | re.DOTALL,
)


def _site(line: str) -> Optional[Tuple[str, str]]:
    from anka.agent import browser_recipes  # Imported here: only these sentences read the folder.

    if SITE_LEARN.fullmatch(line):
        return "site_learn", line
    found = SITE_DO.fullmatch(line)
    if found and _first(found) in browser_recipes.names():
        return "site_do", line
    return None


def _clean(text: str) -> str:
    return " ".join(text.split()).rstrip("?.! ")


# A job on one of the user's places. Without a name, the place is the only one there is; with a
# name, the console takes that place only: the argument then starts with "@".
PLACE_ANY = re.compile(
    r"run this in the cloud\s*:\s*(\S.*)|bunu bulutta çalıştır\s*:\s*(\S.*)", re.IGNORECASE
)
PLACE_NAMED = re.compile(
    r"run this on ([a-z][a-z0-9-]{0,31})\s*:\s*(\S.*)"
    r"|bunu ([a-z][a-z0-9-]{0,31}) üzerinde çalıştır\s*:\s*(\S.*)",
    re.IGNORECASE,
)
# The label workflow: "anka" on an issue starts it, "anka-review" on a pull request reviews it.
LABEL_WORKFLOW = re.compile(
    r"start (?:on |work on )?(?:issues?|tickets?) (?:with|when|by) (?:a |the )?label[\s?.!]*"
    r"|etiketli (?:issue|sorun|konu)\w*(?: \S+)? (?:ile |ile birlikte )?(?:başla|üzerinde çalış)\w*"
    r"|etiket ile (?:issue|sorun|konu)\w* (?:başla|çalış)\w*"
    r"|(?:issue|sorun)\w* (?:bir )?etiket ile (?:başla|çalış)\w*",
    re.IGNORECASE,
)
PLACE_LIST = re.compile(r"show my places|yerlerimi göster", re.IGNORECASE)
# Jobs in the user's own cloud, Lagari Core (anka/execution/lagari_jobs.py): "my cloud" is said so
# that it is not the place of a computer; the numbers are the jobs' numbers in Lagari.
CLOUD_RUN = re.compile(
    r"run this in my cloud\s*:\s*(\S.*)|bunu bulutumda çalıştır\s*:\s*(\S.*)", re.IGNORECASE
)
CLOUD_ASK = re.compile(
    r"stop starting cloud jobs by yourself|bulut işlerini bana sormadan başlatma", re.IGNORECASE
)
# Eight hexadecimal digits, as Lagari gives them; twelve name a job of a place, below.
RUN = r"([0-9a-f]{8}|[0-9]{1,11})"
CLOUD_HERE = re.compile(rf"use job {RUN} here|{RUN} numaralı işi burada kullan", re.IGNORECASE)
CLOUD_JOBS = re.compile(r"how are my cloud jobs|bulut işlerim ne durumda", re.IGNORECASE)
CLOUD_STOP = re.compile(rf"stop job {RUN}|{RUN} numaralı işi durdur", re.IGNORECASE)
CLOUD_SHOW = re.compile(
    rf"show the result of job {RUN}|{RUN} numaralı işin sonucunu göster", re.IGNORECASE
)
# A job is named by its 12-character number, as /place shows it. Turkish puts the verb at the end.
JOB = r"([0-9a-f]{12})"
JOB_STOP = re.compile(rf"stop (?:the )?job {JOB}|{JOB} (?:numaralı )?(?:işi|işini) durdur", re.I)
JOB_LOG = re.compile(
    rf"show (?:the )?last (?:lines|log lines) of job {JOB}"
    rf"|{JOB} (?:numaralı )?(?:işin|işinin) son (?:satırlarını|günlüğünü) göster",
    re.I,
)
JOB_REMOVE = re.compile(
    rf"remove the copy of job {JOB}|{JOB} (?:numaralı )?(?:işin|işinin) kopyasını sil", re.I
)
PUBLISH = re.compile(
    r"publish ([\w./~-]+) to ([\w.-]+/[\w.-]+)"
    r"|([\w./~-]+) klasörünü ([\w.-]+/[\w.-]+) (?:deposuna|reposuna) yayınla",
    re.I,
)
PAGES_LIST = re.compile(r"show my pages|sayfalarımı göster", re.I)
PAGE_DOWN = re.compile(
    r"take down page ([0-9a-f]{12})|([0-9a-f]{12}) (?:numaralı )?sayfayı kaldır", re.I
)


def _first(match: "re.Match[str]") -> str:
    """The text of the one alternative that matched, or "" when it had none."""
    return next((group.strip() for group in match.groups() if group), "")


# Saying yes to a change in an approval folder: the digest Anka showed, and the user's own key file.
APPROVE = re.compile(
    r"approve (?:the )?change ([0-9a-f]{64}) with (?:the )?key (\S.*?)"
    r"|(?:şu )?([0-9a-f]{64}) (?:numaralı )?değişikliği (\S.*?) anahtarıyla onayla",
    re.IGNORECASE,
)

# A run on a program in one sentence: "open Notes and write a list", or "Notes uygulamasını aç ve
# liste yaz". The program is a name with a capital letter, so "open the file and ..." stays a request.
DESK_OPEN = re.compile(
    r"open (?P<name>(?-i:[A-Z])[\w .+&()-]{0,79}?) and (?P<rest>.{1,2000})", re.IGNORECASE
)
DESK_OPEN_TR = re.compile(
    r"(?P<name>(?-i:[A-ZÇĞİÖŞÜ])[\w .+&()-]{0,79}?)\s+(?:uygulamasını|programını)\s+aç(?:\s+ve)?"
    r"\s+(?P<rest>.{1,2000})",
    re.IGNORECASE,
)


# The team's shared setup (anka/company/shared.py): name it, accept what is in it, or look.
SHARE_USE = re.compile(
    r"use the shared (?:setup|folder) (?:at |from )?(\S+)"
    r"|paylaşılan (?:kurulumu|klasörü) (\S+) (?:klasöründen|klasöründe) kullan",
    re.IGNORECASE,
)
SHARE_ACCEPT = re.compile(
    r"accept the shared changes ([0-9a-f]{64})"
    r"|paylaşılan değişiklikleri ([0-9a-f]{64}) (?:özetiyle )?kabul et",
    re.IGNORECASE,
)
BUILD_SHOW = re.compile(
    r"which build is this|what build is this|bu hangi derleme(?:yi)? (?:kullanıyorum|bu)?|hangi derleme",
    re.IGNORECASE,
)
SHARE_SHOW = re.compile(r"show the shared changes|paylaşılan değişiklikleri göster", re.IGNORECASE)


def pick_parts(text: str) -> Optional[List[Tuple[str, str]]]:
    """Two wishes in one sentence ("How much did this cost? Then stop everything."): the console
    action of each, in order, when every part is known by itself; else None, and the whole goes on."""
    parts = everyday_words.split_parts(text)
    if not parts:
        return None
    picks = [pick(part) for part in parts]
    if any(found is None or found[0] in ("desk_open", "chat_handover_stop") for found in picks):
        return None
    return picks  # type: ignore[return-value]


def beside(text: str) -> bool:
    """Whether the sentence, or each of its two wishes, is a known answer that runs while the agent
    works, such as the cost or what was stopped; it is not queued behind the work."""
    picks = pick_parts(text)
    if picks is None:
        found = pick(text)
        picks = [found] if found is not None else []
    return bool(picks) and all(name in everyday_words.BESIDE for name, _ in picks)


def pick(text: str) -> Optional[Tuple[str, str]]:
    """The console action and its argument for a plain sentence, or None for a normal request."""
    line = _clean(text)
    found = DESK_OPEN.fullmatch(line) or DESK_OPEN_TR.fullmatch(line)
    if found:
        # The program's name, a new line, then the rest of the sentence: the request itself.
        return "desk_open", f"{found.group('name').strip()}\n{found.group('rest').strip()}"
    found = PAIR_NEW.fullmatch(line)
    if found:
        return "pair_new", _first(found)
    if PAIR_LIST.fullmatch(line):
        return "pair_list", ""
    found = PAIR_REMOVE.fullmatch(line)
    if found:
        return "pair_remove", _first(found)
    if PAIR_STOP.fullmatch(line):
        return "pair_stop", ""
    if PHONE_PAGE_STOP.fullmatch(line):
        return "phone_stop", ""
    if PHONE_PAGE.fullmatch(line):
        return "phone", ""
    # Everyday sentences with their own exact phrases (anka/cli/everyday_words.py), before the gate.
    found = everyday_words.pick(text)
    if found is not None:
        return found
    if not MAY.search(text):
        return None
    found = SHARE_USE.fullmatch(text.strip())
    if found:
        path = found.group(1) or found.group(2)
        return ("team_use", path) if PATH_LIKE.match(path) else None
    found = SHARE_ACCEPT.fullmatch(text.strip())
    if found:
        return ("team_accept", found.group(1) or found.group(2))
    if SHARE_SHOW.fullmatch(text.strip()):
        return ("team_show", "")
    if BUILD_SHOW.fullmatch(text.strip()):
        return ("build", "")
    found = APPROVE.fullmatch(text.strip())
    if found:
        groups = found.groups()
        key = groups[1] or groups[3]
        return ("approve", f"{groups[0] or groups[2]} {key}") if PATH_LIKE.match(key) else None
    site = _site(line)
    if site is not None:
        return site
    if WEBCALL.fullmatch(line):
        return "webcall", ""
    if COMPANY_RULES.fullmatch(line):
        return "company", ""
    if ANSWER_PICTURE.fullmatch(line):
        return "copy_picture", ""
    for pattern, name, value in VOICE_RULES:
        if pattern.fullmatch(line):
            return name, value
    line = _clean(text)
    found = LOOK_EN.fullmatch(line) or LOOK_TR.fullmatch(line)
    if found:
        return "always_look", f"every 1d {_first(found).strip()}"
    if PROPOSALS.fullmatch(line):
        return "always_proposals", ""
    found = START_PROPOSAL.fullmatch(line)
    if found:
        return "always_start", next(group for group in found.groups() if group)
    found = SKIP_EN.fullmatch(line)
    if found:
        return "queue_skip", f"{found[2]} {' '.join(found[1].replace(',', ' ').split())}"
    found = SKIP_TR.fullmatch(line)
    if found:
        return "queue_skip", f"{found[1]} {' '.join(found[2].replace(',', ' ').split())}"
    found = COMMIT_EN.fullmatch(line) or COMMIT_TR.fullmatch(line)
    if found:
        return "queue_commit", found[1]
    found = AFTER_EN.fullmatch(line)
    if found:
        return "queue_after", f"{found[2]} {found[1].strip()}"
    found = AFTER_TR.fullmatch(line)
    if found:
        return "queue_after", f"{found[1]} {found[2].strip()}"
    found = RESUME_EN.fullmatch(line) or RESUME_TR.fullmatch(line)
    if found:
        return "queue_resume", found[1]
    found = SOURCE_ADD.fullmatch(line)
    if found:
        value = _first(found)
        if PATH_LIKE.match(value) or re.match(r"https?://\S+$", value, re.I):
            return "sources_add", value
        return None
    found = SOURCE_FIND.fullmatch(line)
    if found:
        words = _first(found)
        return ("sources_find", words) if words else ("sources_list", "")
    found = PROVIDER_SIGN_IN.fullmatch(line)
    if found:
        return PROVIDER_ACTIONS[(found.group("name") or found.group("tr")).lower()], ""
    for pattern, name in (
        (SIGN_IN, "sign_in"),
        (SIGN_DONE, "sign_in_done"),
        (SIGN_FORGET, "sign_in_forget"),
        (SIGN_LIST, "sign_in_list"),
        (SIGN_USE, "sign_in_use"),
    ):
        if pattern.fullmatch(line):
            # The whole sentence goes to the command, which reads the site out of it.
            return name, line
    if SIM_RUN.fullmatch(line):
        return "sim_run", ""
    if SIM_PICTURE.fullmatch(line):
        return "sim_picture", ""
    found = DESK_USE.fullmatch(line)
    if found:
        return "desk_use", _first(found)
    if DESK_STOP.fullmatch(line):
        return "desk_stop", ""
    if LINK_SETUP.fullmatch(line):
        return "link_setup", ""
    if DESK_ENTRY.fullmatch(line):
        return "desk_entry", ""
    if ABOUT_ME.fullmatch(line):
        return "memory_about", ""
    found = FORGET.fullmatch(line)
    if found:
        return "memory_forget", _first(found)
    found = REMEMBER_ALL.fullmatch(line)
    if found:
        return "remember_all", _first(found)
    found = RULE.fullmatch(line)
    if found:
        return "rule", _first(found)
    found = SKILL.fullmatch(line)
    if found:
        value = _first(found)
        return ("skill_add", value) if PATH_LIKE.match(value) else None
    if PR_REVIEWS.fullmatch(line):
        return "pr_reviews", ""
    if PLUGIN_BROWSE.fullmatch(line):
        return "plugins_browse", ""
    found = PLUGIN_ALLOW.fullmatch(line)
    if found:
        return "plugins_allow", _first(found)
    found = PLUGIN_CATALOG.fullmatch(line)
    if found:
        value = _first(found)
        return ("plugins_catalog", value) if PATH_LIKE.match(value) else None
    if FULL_SCREEN.fullmatch(line):
        return "fullscreen", ""
    if TOOL_SERVERS.fullmatch(line):
        return "mcp_list", ""
    # The add-ons and packages of the project are looked up in osv.dev, after one yes (/packages).
    if CHECK_ADDONS.fullmatch(line):
        return "packages", ""
    for pattern, name in KNOWN_CONNECT:
        if pattern.search(line):
            address = HTTP_ADDRESS.search(line)
            return (
                "mcp_add",
                f"{name} {address[0]}" if name == "homeassistant" and address else name,
            )
    if PLACE_LIST.fullmatch(line):
        return "place_list", ""
    if LABEL_WORKFLOW.fullmatch(line.strip()):
        return "github_labels", ""
    # A place's job has twelve characters, so it is looked for before a cloud job's shorter number.
    found = JOB_STOP.fullmatch(line)
    if found:
        return "place_stop", _first(found)
    found = JOB_LOG.fullmatch(line)
    if found:
        return "place_log", _first(found)
    found = JOB_REMOVE.fullmatch(line)
    if found:
        return "place_remove_job", _first(found)
    found = PUBLISH.fullmatch(line)
    if found:
        groups = [g for g in found.groups() if g]
        return "publish_run", f"{groups[0]} {groups[1]}"
    if PAGES_LIST.fullmatch(line):
        return "publish_list", ""
    found = PAGE_DOWN.fullmatch(line)
    if found:
        return "publish_down", _first(found)
    found = CLOUD_RUN.fullmatch(line)
    if found:
        return "cloud_run", _first(found)
    if CLOUD_ASK.fullmatch(line):
        return "cloud_ask", ""
    found = CLOUD_HERE.fullmatch(line)
    if found:
        return "cloud_here", _first(found)
    if CLOUD_JOBS.fullmatch(line):
        return "cloud_jobs", ""
    found = CLOUD_STOP.fullmatch(line)
    if found:
        return "cloud_stop", _first(found)
    found = CLOUD_SHOW.fullmatch(line)
    if found:
        return "cloud_show", _first(found)
    found = PLACE_NAMED.fullmatch(line)
    if found:
        name = found.group(1) or found.group(3)
        return "place_run", f"@{name} {(found.group(2) or found.group(4)).strip()}"
    found = PLACE_ANY.fullmatch(line)
    if found:
        return "place_run", _first(found)
    found = KNOWLEDGE_USE.fullmatch(line)
    if found:
        return "knowledge_use", _first(found)
    if KNOWLEDGE_STOP.fullmatch(line):
        return "knowledge_stop", ""
    found = AGAIN_CONNECT.fullmatch(line)
    if found:  # "connect homeassistant again": the same server, asked once more about plain http.
        return "mcp_add", f"again {_first(found)}"
    if SYNC_SETTINGS.fullmatch(line):  # The notes, skills and harmless settings, to the set folder.
        return "sync", "settings"
    found = SYNC.fullmatch(line)
    if found:
        folder = _first(found)
        if folder and not PATH_LIKE.match(folder):
            return None
        return "sync", folder
    found = STAGES_RUN.fullmatch(line)
    if found:
        return "stages", _first(found)
    if OVERVIEW.fullmatch(line):
        return "overview", ""
    if PAGE_OPEN.fullmatch(line):
        return "page", ""
    if PAGE_AGAIN.fullmatch(line):
        return "page", "again"
    if VIEWS_LIST.fullmatch(line):
        return "views_list", ""
    for pattern, name in (
        (VIEWS_OPEN, "views_open"),
        (VIEWS_PANEL, "views_panel"),
        (VIEWS_RUN, "views_run"),
    ):
        found = pattern.fullmatch(line)
        if found:
            return name, _first(found)
    found = GUIDANCE.fullmatch(line)
    if found:
        return "guidance_add", _first(found)
    if AUDIT.fullmatch(line):
        return "audit", ""
    if COMPANY.fullmatch(line):
        return "company", ""
    for pattern, name, value in SESSION_TALK:
        found = pattern.fullmatch(line)
        if found:
            groups = [group.strip() for group in found.groups() if group]
            if name == "chat_handover_stop":
                return name, "stop"
            if (
                value == "carry"
            ):  # The work is the last request of this conversation, by the console.
                return name, ""
            if (
                len(groups) == 1
                and groups[0]
                and name in ("session_start", "session_stop", "chat_handover", "session_all", "new")
            ):
                return name, groups[0]
            if len(groups) == 2 and groups[0] and groups[1]:
                return name, f"{groups[0]} :: {groups[1]}"
            return None
    for pattern, name, value in SITE_RULES + SETUP_RULES + CHAT_RULES:
        found = pattern.fullmatch(line)
        if found:
            if name == "open_chat" and not re.match(r"[\w./~-]+\.json$", _first(found)):
                return None
            if name.startswith("chat_") and value is None:
                return name, " ".join(group for group in found.groups() if group)
            return name, _first(found) if value is None else value
    return None
