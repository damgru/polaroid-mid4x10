# Polaroid MIDB147PCE51.112 · Android 17

**1 stycznia 2027 · Android 17 (AOSP, API 37) uruchamia się do pulpitu w QEMU. Na tablecie nadal działa fabryczny Android 5.1.1.**

- **Na tablecie** (RK3126, ARMv7, 1 GB RAM, 1024×600) sprawdziliśmy m.in. konwersję obrazu i programowy dekoder H.264 z Androida 17, grafikę Mali-400 z fabrycznym sterownikiem oraz zasilanie toru audio. Po ponad 65 godzinach pracy Android 5.1.1 zgłaszał zakończony rozruch i partycję danych zamontowaną do odczytu i zapisu. Fabryczny Android widzi pamięć eMMC i moduł SDIO. Na osobnym kontrolerze microSD nie wykrył karty.
- **W emulatorze** Android 17 na czterech rdzeniach ARMv7 z 1 GB RAM i OP-TEE uruchomił pulpit i odtworzył w WebView film VP9 z dźwiękiem Opus przez HTTP, zarówno lokalnie, jak i z drugiej maszyny ARM przez symulowane Wi-Fi WPA2. W obu próbach po poprawce Mesa odtwarzacz wyświetlił początkowy i końcowy wzór. Mikser nie wykazał pełnych bloków ciszy między tonami. W dwóch wcześniejszych próbach do miksera trafiło 1,09 i 1,22 s ciszy. Stabilność nadal wymaga testów.
- **Przed pierwszym rozruchem na płycie** trzeba sprawdzić drogę powrotu do systemu fabrycznego niezależną od zawodnej eMMC. Po poprzednim przejściu przez tryb Loader tablet wymagał naprawy, żeby znów się uruchomić. Na płycie pozostaje do sprawdzenia sprzętowa ochrona kluczy. Obraz 2 GiB przeszedł kontrolę systemu plików, usług USB, konfiguracji ADB, kodeków i reguł SELinux.

## Galeria · Android 17 w QEMU

Zrzuty z prób na ARMv7 z 1 GB RAM, z wyjątkiem osobnego testu podglądu aparatu z 512 MiB. Kliknij obraz, żeby zobaczyć pełne 1024×600 pikseli.

| Animacja rozruchowa | Uruchamianie sesji Androida |
| --- | --- |
| [![Trzy punkty animacji startowej, podświetlony prawy punkt](polaroid/gallery/boot.png)](polaroid/gallery/boot.png) | [![Komunikat Tablet is starting i pasek postępu](polaroid/gallery/start.png)](polaroid/gallery/start.png) |

| Tapeta i przyciski nawigacyjne | Pulpit Launcher3 po wybudzeniu |
| --- | --- |
| [![Interfejs podczas ładowania pulpitu z trzema przyciskami nawigacji](polaroid/gallery/navigation.png)](polaroid/gallery/navigation.png) | [![Pulpit Androida z wyszukiwarką, ikonami i poziomem baterii 97%](polaroid/gallery/launcher.png)](polaroid/gallery/launcher.png) |

| Ustawienia systemowe | Ekran i jasność |
| --- | --- |
| [![Wyszukiwarka i kategorie ustawień Androida 17](polaroid/gallery/settings.png)](polaroid/gallery/settings.png) | [![Jasność 87%, wygaszanie po 10 minutach i opcja ciemnego motywu](polaroid/gallery/display.png)](polaroid/gallery/display.png) |

| Sieć i internet · QEMU z VKMS | Wi-Fi po rozłączeniu · QEMU z VKMS |
| --- | --- |
| [![Panel Network and internet z dostępnymi sieciami](polaroid/gallery/network.png)](polaroid/gallery/network.png) | [![Włączone Wi-Fi i zapisana sieć midlab z komunikatem Saved / No internet access](polaroid/gallery/wifi.png)](polaroid/gallery/wifi.png) |

W tej próbie Android połączył się z testową siecią WPA2, dostał adres przez DHCP i odebrał odpowiedź HTTP z drugiej maszyny ARM. Około trzech minut później stracił połączenie. Zrzuty pokazują stan po rozłączeniu. Sieć testowa jest odizolowana od internetu.

| Wcześniejsza próba za ekranem blokady | Launcher3 przed odtworzeniem filmu przez Wi-Fi |
| --- | --- |
| [![Powiadomienie Androida o braku internetu w izolowanej sieci midlab](polaroid/gallery/lock-wifi.png)](polaroid/gallery/lock-wifi.png) | [![Pulpit po zamknięciu ekranu blokady w próbie WPA2 z wirtualnym ekranem VKMS](polaroid/gallery/peer-home.png)](polaroid/gallery/peer-home.png) |

| Ekran blokady po wybudzeniu | Uruchamianie Ustawień |
| --- | --- |
| [![Zegar na ekranie blokady i ikona baterii 56% w prawym górnym rogu](polaroid/gallery/battery-lock.png)](polaroid/gallery/battery-lock.png) | [![Ikona koła zębatego podczas otwierania Ustawień przy 56% baterii](polaroid/gallery/settings-start.png)](polaroid/gallery/settings-start.png) |

| Zasilacz i USB · ładowanie | Praca na baterii |
| --- | --- |
| [![Widok Battery z napisem Charging i zieloną ikoną 97%](polaroid/gallery/battery-charge.png)](polaroid/gallery/battery-charge.png) | [![Widok Battery z napisem Not charging i paskiem wypełnionym w 56%](polaroid/gallery/battery-discharge.png)](polaroid/gallery/battery-discharge.png) |

| Aplikacja z dwóch plików APK · ARMv7 | Informacje o aplikacji w Ustawieniach |
| --- | --- |
| [![Split APK probe potwierdza załadowanie biblioteki 32-bitowej na Androidzie 17](polaroid/gallery/split-apk.png)](polaroid/gallery/split-apk.png) | [![Android pokazuje szczegóły zainstalowanej aplikacji Split APK probe](polaroid/gallery/split-info.png)](polaroid/gallery/split-info.png) |

| Zapis i odczyt obrazu przez aplikację | Pliki Androida · Pobrane z filtrem obrazów |
| --- | --- |
| [![Aplikacja odczytała widok gór nad wodą i potwierdziła zgodność 57 600 pikseli](polaroid/gallery/download-probe.png)](polaroid/gallery/download-probe.png) | [![Miniatura MID4X10.png w systemowym widoku Downloads po wybraniu Images](polaroid/gallery/downloads.png)](polaroid/gallery/downloads.png) |

| Przed poprawką · cztery usunięte foldery na liście | Po poprawce · tylko zapisany obraz |
| --- | --- |
| [![Pobrane pokazują cztery usunięte foldery testowe i miniaturę PNG](polaroid/gallery/downloads-stale.png)](polaroid/gallery/downloads-stale.png) | [![Pobrane bez filtra pokazują tylko MID4X10.png po dwóch próbach usuwania katalogu](polaroid/gallery/downloads-clean.png)](polaroid/gallery/downloads-clean.png) |

| Ponowny odczyt i usunięcie PNG po restarcie aplikacji | Pobrane po usunięciu ostatniego pliku |
| --- | --- |
| [![Aplikacja potwierdza ponowny odczyt, porównanie 57 600 pikseli i usunięcie pliku](polaroid/gallery/download-deleted.png)](polaroid/gallery/download-deleted.png) | [![Systemowe Pliki pokazują pusty katalog Downloads z komunikatem No items](polaroid/gallery/downloads-empty.png)](polaroid/gallery/downloads-empty.png) |

| Druga aplikacja czeka na zdjęcie | Systemowy wybór zdjęć · ekran przed wyborem pliku |
| --- | --- |
| [![Komunikat Waiting for photo selection w aplikacji odczytującej](polaroid/gallery/picker-reader.png)](polaroid/gallery/picker-reader.png) | [![Android 17 pokazuje zakładki Photos i Albums oraz informację o dostępie tylko do wybranych zdjęć](polaroid/gallery/photo-picker.png)](polaroid/gallery/photo-picker.png) |

| Miniatura PNG w sekcji Recent | Zdjęcie otwarte w drugiej aplikacji |
| --- | --- |
| [![Miniatura gór i zachodu słońca w systemowym oknie wyboru](polaroid/gallery/photo-picker-grid.png)](polaroid/gallery/photo-picker-grid.png) | [![Czytnik potwierdza dostęp tylko do odczytu i zgodność 57 600 pikseli](polaroid/gallery/photo-grant.png)](polaroid/gallery/photo-grant.png) |

W [próbie z dwiema aplikacjami](polaroid/README.md#cross-app-android-17-photo-picker-check) na Androidzie 17 w QEMU pierwsza zapisała obraz w Pobranych. Po wybraniu miniatury druga dostała dostęp do pliku tylko do odczytu i potwierdziła zgodność wszystkich 57 600 pikseli. Żadna z nich nie prosiła o dostęp do całej pamięci. Górna para pokazuje wcześniejsze próby.

| Camera2 · konfiguracja | Camera2 · podgląd | Camera2 · seria YUV | Camera2 · JPEG | Sterownik · VKMS |
| --- | --- | --- | --- | --- |
| [![Konfiguracja podglądu Camera2 640×480 w QEMU](polaroid/gallery/camera2-configure.png)](polaroid/gallery/camera2-configure.png) | [![Podgląd Camera2 w serii 45 klatek z wirtualnego aparatu](polaroid/gallery/camera2-repeat.png)](polaroid/gallery/camera2-repeat.png) | [![Druga klatka serii Camera2](polaroid/gallery/camera2.png)](polaroid/gallery/camera2.png) | [![Camera2 po zdekodowaniu zdjęcia 640×480 przy jakości 90](polaroid/gallery/camera2-jpeg.png)](polaroid/gallery/camera2-jpeg.png) | [![Wzór 640×480 na środku wirtualnego ekranu 1024×600](polaroid/gallery/camera-preview.png)](polaroid/gallery/camera-preview.png) |

**Pięć sesji Camera2 w jednym rozruchu Androida 17.** Drugi zrzut pokazuje podgląd z udanej próby na ARM w QEMU. Aplikacja sprawdziła 45 klatek w trzeciej sesji. W piątej odebrała kolejnych 33 i przez [PixelCopy](polaroid/android/camera2probe/#check-two-rendered-preview-patterns) porównała po 307 200 pikseli dwóch wzorów w oknie. Liczby klatek dotyczą odbioru przez aplikację. Panel odświeżał się wolniej.

W [porównaniu dwóch rozruchów](polaroid/android/camera2probe/#launch-delays-between-clients) aplikacja z wyłączonymi zrzutami na ekranie ostatnich aplikacji zaliczyła wszystkie pięć sesji. Od startu procesu do połączenia z systemem upłynęło 0,76–1,26 s. Przy włączonych zrzutach trwało to 4,13–86,04 s, a jedna sesja podglądu przekroczyła limit 64 klatek. To pomiary w QEMU, bez czasu potrzebnego na otwarcie aparatu.

Pozostałe zrzuty pokazują wcześniejsze próby konfiguracji, serii YUV i zdjęcia JPEG oraz [test sterownika](polaroid/kernel/README.md#camera-preview-through-vkms-writeback) bez aplikacji. Źródłem obrazu był wzór testowy z symulowanego kontrolera kamery. Fizyczne matryce pozostają do sprawdzenia.

| Camera2 · przepełnienie kolejki podglądu | Camera2 · powrót obrazu po ponownym otwarciu |
| --- | --- |
| [![Komunikat FAIL i preview backlog po odbiorze serii](polaroid/gallery/camera2-backlog.png)](polaroid/gallery/camera2-backlog.png) | [![Wzór testowy po ponownym otwarciu kamery w tym samym rozruchu Androida](polaroid/gallery/camera2-reopen.png)](polaroid/gallery/camera2-reopen.png) |

**Przed poprawką** po przepełnieniu kolejki aplikacja ponownie otworzyła aparat i wyświetliła zdjęcie. [Test całej serii](polaroid/gallery/README.md#powrót-obrazu-po-błędzie-podglądu) wykrył spóźnione wyniki poprzedniego procesu i odrzucił tę sesję.

| Otwieranie aplikacji testowej | WebView · nieudana próba odtwarzania |
| --- | --- |
| [![Ekran startowy aplikacji MidWebProbe z ikoną Androida](polaroid/gallery/webview-start.png)](polaroid/gallery/webview-start.png) | [![Przycisk odtwarzania pozostał na ekranie mimo dekodowania filmu](polaroid/gallery/video-poster.png)](polaroid/gallery/video-poster.png) |

| Film VP9 w WebView · początek | Film VP9 w WebView · koniec |
| --- | --- |
| [![Początkowy wzór VP9 z czerwonym polem w lewym górnym rogu](polaroid/gallery/video-first.png)](polaroid/gallery/video-first.png) | [![Końcowy wzór VP9 z czerwonym polem w prawym dolnym rogu](polaroid/gallery/video-last.png)](polaroid/gallery/video-last.png) |

| VP9 przez WPA2 · początek | VP9 przez WPA2 · koniec |
| --- | --- |
| [![WebView po pobraniu filmu z drugiej maszyny ARM, czerwone pole u góry po lewej](polaroid/gallery/peer-first.png)](polaroid/gallery/peer-first.png) | [![Koniec filmu z sieci w WebView, czerwone pole na dole po prawej](polaroid/gallery/peer-last.png)](polaroid/gallery/peer-last.png) |

Obie klatki i pulpit Launcher3 pochodzą z jednego rozruchu Androida 17. Odtwarzacz czekał na potwierdzenie adresu interfejsu Wi-Fi przez Androida przed wysłaniem pierwszego żądania. Druga maszyna ARM wysłała cały plik WebM, WebView wyświetlił oba wzory, a Android potwierdził dekodowanie Opus i aktywne odtwarzanie. Usługi audio działały bez restartu. Sieć testowa WPA2 była odizolowana od internetu.

Ustawienia otworzyliśmy poleceniami Androida. Odczyty 97% i 56% pochodzą z oddzielnych uruchomień z symulowanym układem AXP192. Powiadomienie o debugowaniu dotyczy wirtualnego USB, które działa niezależnie od symulacji ładowania. Widoczne opcje Wi-Fi i Bluetooth nie potwierdzają działania modułów radiowych.

Android zainstalował naszą [aplikację testową](polaroid/README.md#armv7-split-apk-on-android-17-in-qemu) z dwóch plików APK. Pierwszy zawiera kod Javy, a drugi bibliotekę ARMv7. Zielony napis pojawia się po wywołaniu funkcji z tej biblioteki.

Obraz gór powstał w aplikacji testowej. W dwóch osobnych uruchomieniach porównaliśmy Pobrane bez filtra. Przed poprawką Android nadal pokazywał usunięte foldery. Po poprawce wpisy znikały bez ręcznego skanowania. Po restarcie aplikacja odczytała PNG, sprawdziła wszystkie piksele i usunęła plik. Na ekranie „Reopened and deleted” widać jeszcze obraz z pamięci aplikacji. [Opis testu pamięci](polaroid/README.md#android-storage-accounting-and-scoped-downloads) zawiera też pomiary zajętego miejsca.

W nieudanej próbie WebView zdekodował pierwszą klatkę, ale w oknie pozostał przycisk odtwarzania. W drugim teście odtwarzacz wyświetlił lokalny film VP9 z dźwiękiem Opus. Kolorowe pola pozwalają sprawdzić, czy obraz zmienia się w trakcie odtwarzania. Chrome i YouTube czekają na osobne próby.

[Jak przechwytujemy i aktualizujemy zrzuty](polaroid/gallery/README.md)

<!-- Po zmianie widocznej funkcji odśwież galerię zgodnie z polaroid/gallery/README.md.
     Przy każdym nowym wyniku testu portu aktualizuj datę, etap i właściwy wiersz.
     Odróżniaj QEMU, system fabryczny i Androida 17 na urządzeniu. -->
## Postęp do pierwszego uruchomienia na tablecie

**3 z 5 etapów zakończone.** Etapy mają różny zakres, więc licznik nie określa procentu wykonanej pracy.

- [x] **1. Rozpoznać płytę.** Potwierdzono model, układ partycji i konfigurację sprzętu w fabrycznym systemie.
- [x] **2. Uruchomić podstawy Androida 17 na ARMv7.** W QEMU wystartowały jądro, Android init, Binder i środowisko aplikacji ART.
- [x] **3. Uruchomić pulpit w QEMU.** Android zakończył rozsyłanie `BOOT_COMPLETED`. Po wybudzeniu widać Launcher3 i pasek stanu.
- [ ] **4. Uruchomić Androida 17 na fizycznej płycie.** W QEMU Android 17 odczytał partycje z obrazu SD 4 GiB przez kontroler RK3126 i zakończył rozruch użytkownika 0. W serii pięciu prób na jednym wirtualnym rdzeniu bez OP-TEE trzy przeszły pełny test wybudzenia. W jednej z pozostałych zrestartowała się usługa audio, a w drugiej pulpit po raz pierwszy przejął ekran dopiero po wybudzeniu. Próby wymagały testowego KeyMint i diagnostycznego źródła losowości. Nowy wariant zawiera kod inicjalizacji DDR 2.03, MiniLoader 2.25 i cztery kopie U-Boota. W osobnej próbie QEMU po starcie OP-TEE MiniLoader przeniósł kod i tablicę wyjątków. W QEMU OP-TEE przejął testowe przerwanie FIQ, zamaskował jego nieobsługiwane źródło i wznowił MiniLoader. Zwykłe IRQ pozostało oczekujące. Nie sprawdziliśmy, czy BootROM wybierze kartę i uruchomi ten kod. Potrzebne są działający KeyMint, test startu z microSD i sprawdzona droga odzyskiwania niezależna od eMMC.
- [ ] **5. Potwierdzić samodzielny start do pulpitu.** Po pełnym wyłączeniu tablet ma uruchomić Androida 17 bez komputera i reagować na dotyk.

**Dlaczego pierwszy start na jednym rdzeniu?** W [teście kodu ARM](polaroid/kernel/README.md#comparing-the-rk3126-secondary-cpu-reset-lines) fabryczne jądro używało bitów resetu 1–3 dla dodatkowych rdzeni. Sterownik nowego jądra z odziedziczoną konfiguracją RK3128 zapisywał bity 5–7. Eksperymentalna konfiguracja odtworzyła wybór fabryczny w symulacji. W osobnej kompilacji ARM poprawiliśmy też obsługę błędów resetu. W 12 próbach, które wcześniej zawiodły, jądro po poprawce rozpoznało błędy. Po nieudanym zwolnieniu resetu nie przekazało rdzeniowi adresu startowego. Oba jądra diagnostyczne USB i USB z ekranem mają wyłączony start dodatkowych rdzeni. Na płycie trzeba jeszcze sprawdzić zegary i reakcję procesora.

**Co blokuje pierwszą próbę na tablecie?** Fabryczny system nie wykrywa microSD, a po poprzednim restarcie przez Loader trzeba było naprawić system. Do testu potrzebna będzie pusta karta microSDHC (np. 16 GB) i czytnik. Najpierw trzeba zabezpieczyć dane i sprawdzić drogę odzyskiwania. [Kontrola obrazu](polaroid/kernel/README.md#read-only-comparison-after-reinserting-a-microsd) przeszła dla obu wariantów diagnostycznych. Odrzuciła starsze jądro z automatycznym restartem i obraz z pomylonym wariantem ekranu. W obu plikach sprawdziliśmy również, że wszystkie luki między obszarami rozruchowymi i reszta obrazu są wyzerowane. Zmiana ostatniego bajtu kopii została wykryta w sektorze 31 116 287. Nie sprawdziliśmy jeszcze fizycznej karty. Pierwszą próbą będzie uruchomienie z karty programu diagnostycznego bez montowania eMMC i potwierdzenie przez USB, że przejął sterowanie. W symulacji nawet po braku odpowiedzi eMMC i błędach trzech kopii U-Boota czwarta kopia odczytała z karty program diagnostyczny. Z przekazaną przez nią konfiguracją Linux uruchomił PID 1 i sprawdził trzy urządzenia Binder. W QEMU oba warianty diagnostyczne (USB i USB z ekranem) pozostały aktywne przez 30 sekund. W osobnych 16-sekundowych próbach po wymuszeniu awarii jądra oba warianty i nowe jądro Androida 17 pozostały zatrzymane. Poprzednie jądra USB i Androida 17 restartowały się po 10 sekundach. Na wirtualnej karcie 4 GiB potwierdziliśmy wyłączenie restartu po przekazaniu parametrów przez U-Boota i start drugiego etapu Androida. W osobnej symulacji oryginalny U-Boot doszedł do komend CMD0 i CMD8. Po jednym lub dwóch błędach zegara U-Boot ponowił inicjalizację i dotarł do CMD8 we wszystkich 12 symulacjach. Przy trzech kolejnych błędach zakończył wszystkie 27 prób przed CMD0. W kolejnej symulacji fabryczny U-Boot wybrał rozruch SD i odczytał całe 12 MiB partycji rozruchowej Androida 17 w trybie jedno- i czterobitowym. Odrzucił odczyty przekraczające koniec karty. Zasilanie gniazda pozostaje do sprawdzenia na płycie. Nie wiadomo jeszcze, czy BootROM wybierze kartę ani czy tablet zgłosi wynik przez USB.

**Zużycie pamięci przy starcie w QEMU.** [Wcześniejsza kompilacja Ustawień](polaroid/README.md#ahead-of-time-compilation-of-settings-for-armv7) powiększyła plik ODEX o 48,6 MiB. Android uruchomił Ustawienia trzy razy. Nie potwierdziliśmy przyspieszenia. W osobnej próbie na obrazie ze stałymi partycjami wyłączenie powiadomienia DSU pozwoliło ukończyć rozruch bez dwóch procesów tej usługi. W [kolejnym teście DSU](polaroid/android/dsu/) odbiornik pozostał aktywny. Gdy Android nie wykrył zainstalowanego systemu dodatkowego, pominął uruchomienie drugiego procesu. Oszczędności pamięci jeszcze nie zmierzyliśmy.

Po pierwszym rozruchu pozostaną testy wszystkich funkcji poniżej i stabilności w codziennym użyciu. Pierwszą kontrolę przez USB wykonuje `python3 -B polaroid/accept_device.py`. Na podłączonym tablecie z fabrycznym Androidem skrypt prawidłowo zatrzymał się przed testami funkcji. Test sprawdza też, czy Android 17 wykrywa oba aparaty, wejście i wyjście audio, akcelerometr, baterię i pamięć współdzieloną użytkownika 0. Kryteria prób sprzętowych opisuje sekcja „Physical acceptance” w `polaroid/README.md`.

## Co działa, a co wymaga pracy

Każdy wynik dotyczy środowiska wskazanego w tabeli. **Na Polaroidzie przetestowaliśmy pojedyncze komponenty pod fabrycznym systemem. Pełny Android 17 jeszcze na nim nie wystartował.**

| Obszar | Stan | Potwierdzony wynik i ograniczenie |
| --- | --- | --- |
| Podstawy Androida 17 | 🟢 Działa w QEMU | W QEMU z 1 GB RAM zarówno dwa, jak i cztery rdzenie wystarczyły do ukończenia rozruchu i wyświetlenia pulpitu. Z LVDS i OP-TEE U-Boot oraz Android wystartowały z tego samego obrazu SD. Na dwóch rdzeniach ruszyły Zygote i SurfaceFlinger. W nowej próbie z LVDS i OP-TEE Linux uruchomił cztery wirtualne rdzenie i wystartował Android `init`. W obu konfiguracjach zabezpieczenie odrzuciło cztery błędne warianty startu. Na jednym rdzeniu system zakończył rozsyłanie `BOOT_COMPLETED` dla użytkownika 0 po około 42,5 min czasu gościa. Część rozruchu nadal wymaga symulacji i debuggera. Wystąpiły przestoje RCU. Po aktualizacji UprobeStats Android załadował 25 programów i 15 map BPF. Nie sprawdziliśmy odbioru zdarzeń z metod Java. W osobnym teście bez OP-TEE Android zakończył rozsyłanie `BOOT_COMPLETED` dla użytkownika 0. W 360 próbkach i na kopii partycji danych nie znaleźliśmy śladów awarii ani braku odpowiedzi aplikacji. Launcher3 na krótko przejął pierwszy plan. Na tablecie pozostaje Android 5.1.1. |
| Pamięć i pliki | 🟡 Częściowo | Na wirtualnej karcie 7,40 GiB Android 17 zamontował powiększoną partycję `/data` (4 GiB). Uruchomiły się `servicemanager` i `logd`. W osobnej próbie w QEMU dane przetrwały restart. W próbie z kartą SD wykryliśmy zatrzymanie zegara planisty mimo działających przerwań. Po dodaniu modelu drugiego timera Rockchip zegar ruszył. Android 17 zamontował `/metadata` i `/system` z emulowanej karty SD. W obu przypadkach potwierdziliśmy przerwanie PL330 i zakończenie transferu DMA, a następnie przejście do drugiego etapu `init`. W osobnej próbie fabryczne jądro 3.10 odczytało przez emulowany kontroler DMA tablicę partycji testowej karty SDHC 4 GiB. Początek i długość partycji zgadzały się co do sektora. Po zmianie kolejności przerwań w modelu karty SD do startu SurfaceFlingera nie było ostrzeżeń o opóźnieniu. W dwóch próbach kontrolnych było ich 121 i 273. Na czterech rdzeniach po dwóch nieudanych próbach montowania system ostatecznie udostępnił katalog użytkownika 0 przez FUSE. Powiadomienie o stanie woluminu zawiodło. Po poprawce obsługi deskryptora pierwszy montaż przekroczył limit po 21,177 s. Druga próba uruchomiła FUSE. Android nadal zgłosił błąd powiadomienia, ale po rozruchu [dwa procesy zapisały, odczytały i usunęły obraz](polaroid/android/fuse-start/#arm-bind-only-retry-and-downloads). W [teście awarii MediaProvider](polaroid/android/fuse-start/#mediaprovider-restart-between-downloads-operations) nowy proces uruchomił wątek FUSE po 7,266 s. Aplikacja odczytała wszystkie 57 600 pikseli i usunęła plik. W osobnej próbie [otwieranie trzech baz](polaroid/android/leveldb/#per-store-timing-in-the-private-arm-build) zajęło 12,851 s i przekroczyło 10-sekundowy limit powiadomienia. |
| Grafika i pulpit | 🟡 Częściowo | W [próbie z szybszym wykrywaniem rozruchu](polaroid/ram/wifi_guest/peer.md#cache-and-startup-experiments) Android ponownie uruchomił SystemUI po braku odpowiedzi dostawcy treści. W jednej próbie sieciowej na czterech rdzeniach proces Ustawień przekroczył limit 10 s w `VirtualRefBasePtr.finalize()`. System dokończył rozruch. **Po poprawce Mesa** oba rozruchy w QEMU dotarły do Launcher3. W jednym otworzyliśmy Ustawienia i sekcję Ekran, po czym wróciliśmy do Launcher3. Oba pomiary fokusu wykonano po zakończeniu rozruchu, więc zabrakło pomiaru w trakcie startu. W QEMU na jednym rdzeniu dwukrotnie uzyskaliśmy fokus pulpitu, po czym zakończył się Launcher3 lub SystemUI. Z poprawką XML Launcher3 przekroczył limit czasu zwalniania zasobów APK. Pierwsza kontrola okien wykazała brak fokusu. W próbie kontrolnej przestała odpowiadać usługa ekranu blokady. Po zmianie priorytetu wątku finalizacji nadal wystąpiła awaria `system_server` na jednym rdzeniu. W diagnostyce bez dostępu do pamięci masowej potwierdziliśmy w QEMU ustawienie wyjścia zasilania LCD, sterowanie podświetleniem i wszystkie 614 400 pikseli wzoru kontrolnego w buforze wskazanym przez kontroler obrazu. Fizyczny ekran czeka na próbę. W QEMU z jednym rdzeniem i 1 GB RAM po zmianie priorytetu RenderEngine ten sam proces Launcher3 odzyskał fokus po wybudzeniu. Trzy z czterech prób ze zwykłym priorytetem przeszły pełną kontrolę po 480 próbek. W czwartej próbie pulpit po raz pierwszy uzyskał fokus dopiero po wybudzeniu. W trzech kolejnych próbach po dwa wybudzenia okno Launcher3 odzyskiwało wejście po 56,66–72,45 s czasu emulatora. W jednej próbie po wybudzeniu gest otworzył listę aplikacji w 0,57 s, a Wstecz przywrócił pulpit po 13,93 s. Monitor płynności przekroczył limit czasu. W dwóch powtórkach gest otworzył wyszukiwarkę zamiast listy aplikacji. W jednej z nich przy pierwszym wygaszeniu ekranu przestała działać usługa audio. Po przeniesieniu gestu nad pasek wyszukiwania lista otworzyła się po 28,33 s, a powrót trwał 7,27 s. W próbie bez animacji pulpit zarejestrował długie przytrzymanie zamiast przesunięcia. Powtórka ze standardowymi animacjami i pomiarem czasu procesora dla audio przeszła oba wybudzenia i gesty. Otwarcie i powrót trwały 26,61 s i 8,95 s. Z nowym priorytetem finalizacji na dwóch i czterech rdzeniach fokus uzyskał Launcher3. Na dwóch rdzeniach przestał odpowiadać proces pobierania plików, na czterech panel powiadomień. Android zakończył SystemUI w próbie czterordzeniowej. W kolejnej próbie na czterech rdzeniach Launcher3 przerwał start po błędzie odczytu cienia ikony. Na dwóch rdzeniach przekroczył limit czasu w `WindowContext.finalize()`. W próbie z awaryjnym rysowaniem cienia Launcher3 zakończył pracę po utracie powierzchni EGL. Wykryliśmy brak wirtualnego węzła graficznego Rockchip w dwóch jądrach testowych. Po jego przywróceniu 8 z pierwszych 10 prób na czterech rdzeniach przeszło obie kontrole fokusu Launcher3, kontrolę jasności i wirtualnego USB. Do drugiego pomiaru fokusu nie wykryliśmy w tych ośmiu próbach przestojów RCU. W dwóch pozostałych rozruch przerwała awaria system_server lub SystemUI. Jedna z prób obejmowała SystemUI dla 1 GB RAM. W gotowym APK tryb małej pamięci pomija 10 animacji ikony blokady i zachowuje 7 stanów ikony. Sprawdziliśmy zgodność wszystkich 152 plików ODEX. W osobnym wariancie ze wspólnym wątkiem WM Shell zabrakło tej optymalizacji. Przy zawieszeniu SystemUI główny wątek wczytywał animowaną ikonę. Sam zrzut nie rozstrzyga przyczyny zawieszenia. Po połączeniu obu zmian Android zakończył rozruch. W pierwszej kontroli fokus miał panel powiadomień. Po zniknięciu blokady końcowa kontrola okien potwierdziła pulpit Launcher3. Test wymaga obu wyników, więc WebView nie wystartował. Powtórka przeszła obie kontrole. Ograniczenie obsługi zwykłych rozgłoszeń do jednej kolejki nie zapobiegło opóźnieniu w osobnej próbie. Na tablecie Mali-400 działa w Androidzie 5.1.1. Sterownik Lima czeka na test w Androidzie 17. |
| Głośniki, słuchawki i mikrofon | 🟡 Częściowo | Na tablecie sprawdzono zasilanie toru audio podczas odtwarzania ciszy. W symulacji sprawdziliśmy 35 awarii przy usypianiu kodeka. Po resecie warstwa audio może ponownie włączyć wolny tor na żądanie aplikacji. W teście z symulowanym mikserem zamknięcie strumienia zachowało wybrany później inny mikrofon lub inne wyjście. Sterownik RK3126 przeszedł 52 symulowane przypadki błędów zapisu przy odtwarzaniu i zmianie wyjścia. W QEMU ograniczenie pamięci podręcznej do ośmiu procesów nie zapobiegło restartowi serwera audio podczas tworzenia ścieżki. Podczas startu systemu ustawienie głośności przekroczyło limit 5 s i usługa dźwięku uruchomiła się ponownie. W QEMU pakiet z obsługą mikrofonu i odtwarzania dotarł do pulpitu bez restartu usług audio. W osobnej próbie bez OP-TEE rejestracja klienta AudioFlinger trwała 5,91 s przy limicie 5 s. Przy domyślnym priorytecie RenderEngine inny test przekroczył limit podczas przekazywania stanu ekranu do modułów audio. W obu przypadkach Android ponownie uruchomił usługę audio. W próbie z jednym rdzeniem pobranie listy portów przekroczyło limit. Po skopiowaniu portów upłynęło 55,68 s, z czego wątek spędził na procesorze 157 ms. Usługa została uruchomiona ponownie. W QEMU mikser rozpoznał oba tony. Dwie próby wykazały ponad sekundę ciszy już na wejściu miksera. W pliku źródłowym nie znaleźliśmy takiej przerwy. W najnowszym teście odtwarzacz i mikser zgłosiły zgodne wyniki bez przerwy wewnątrz sygnału. Brakuje prób odsłuchu i nagrania na Androidzie 17. |
| Wi-Fi i Bluetooth | 🟡 Częściowo | W [próbie WPA2 z domyślnymi ustawieniami mac80211](polaroid/ram/wifi_guest/peer.md) Android w QEMU uzyskał adres i odebrał odpowiedź HTTP. Po 24,4 s od połączenia stracił sieć, zanim odtwarzacz rozpoczął pobieranie filmu. Profil SD łączy sterowniki Wi-Fi i Bluetooth z obsługą powiadomień sieciowych Androida 17. Na jądrze z obrazu SD w QEMU sprawdziliśmy bezczynność i limit transferu dla IPv4 i IPv6 na interfejsie lokalnym. W QEMU obie symulowane wersje kontrolera Bluetooth odebrały firmware i potwierdziły reset HCI. Android załadował wszystkie 6 modułów radiowych. Na minimalnym Linuksie ARMv7 dwie symulowane stacje połączone przez WPA2-PSK z CCMP [przesłały przez HTTP cały plik WebM](polaroid/ram/wifi_guest/peer.md#binary-range-transfer). Klient sprawdził oba zakresy i wszystkie 25 730 bajtów. W QEMU Android 17 połączył się przez WPA2-PSK z CCMP, uzyskał adres przez DHCP, przeszedł ping i pobrał 8 bajtów przez HTTP z drugiej maszyny ARM. Bez dodatkowej diagnostyki sterownika potwierdził połączenie w 109 odczytach przez 5 min 35 s po transferze. W pierwszej próbie utracił połączenie podczas pingowania, a drugą zakończyliśmy po 4 min 27 s obserwacji. W otwartej sieci po dwóch rozłączeniach dwie kolejne próby utrzymały połączenie ponad pięć minut po pobraniu danych przez HTTP. W teście ARMv7 sterownik RTL8723BS obsłużył rozłączenie przy braku pamięci i zachował stan bieżącego połączenia po odrzuceniu polecenia zmiany sieci. W teście ARMv7 [opcjonalna kontrola szybkości UART](polaroid/kernel/README.md#h5-baud-readback) zatrzymała wysyłanie firmware’u, gdy port pozostał przy 115 200 zamiast 1 500 000 bodów. Z nowym jądrem Android w QEMU załadował sterowniki radiowe z karty i dotarł do drugiego etapu init. Przeszły 44 testy sterowników. Po błędzie [wznowienia wątku Wi-Fi](polaroid/kernel/README.md#rtl8723bs-command-worker-restart) udało się ponowić próbę na tym samym symulowanym adapterze. RTL8723BS [zamyka kolejkę poleceń](polaroid/kernel/README.md#rtl8723bs-command-queue-shutdown) przed jej opróżnieniem, także po przerwaniu pracy wątku. [Zmiana trybu Wi-Fi](polaroid/kernel/README.md#rtl8723bs-mode-reservation-before-disconnect) rezerwuje pamięć przed rozłączeniem. Zatrzymanie kolejki już po przyjęciu rozłączenia zgłasza błąd, ale poprzednie połączenie zostaje utracone. W QEMU Bluetooth H5 osiągnął stan ON, ale w dwóch próbach zatrzymał start Androida. Na płycie SDIO pozostaje wyłączone do sprawdzenia napięcia. Dostęp do Internetu i parowanie na tablecie czekają na test. |
| Ekran i dotyk | 🟡 Częściowo | W QEMU SurfaceFlinger rozpoznał ekran LVDS 1024×600 przy 55,80 Hz. Aplikacja odebrała 8 z 8 zdarzeń symulowanego gestu po błędzie resetu. W siedmiu dodatkowych próbach wybudzenia w QEMU sterownik Silead obsłużył błędy odczytu bez zbędnych zapisów firmware’u i odzyskał przerwania. Wspólny obraz SD zawiera sterowniki dotyku, Wi-Fi i Bluetooth. W [teście konfiguracji ekranu](polaroid/android/fuse-start/README.md#input-device-checks-during-display-configuration) dla przycisków GPIO i dotyku zmniejszyliśmy liczbę zapytań do sterownika z dwóch do jednego. Wpływ na czas rozruchu pozostaje nieznany. Fizyczny kontroler dotyku pozostaje wyłączony do sprawdzenia zasilania i kalibracji na płycie. |
| Wideo przez Wi-Fi | 🟡 Częściowo | W [QEMU](polaroid/ram/wifi_guest/peer.md#network-id-and-playback-result) WebView odtworzył VP9 i zgłosił aktywne audio Opus. Próba z wydłużonym czasem oczekiwania na radio potwierdziła obie klatki i ciągłość usług audio. Przy domyślnych ustawieniach połączenie zerwało się po pobraniu nagłówka. |
| Wideo | 🟡 Częściowo | W dwóch próbach po poprawce Mesa test VP9 i Opus przeszedł, w tym raz po powrocie z Ustawień. W QEMU PixelCopy potwierdził początkowy i końcowy wzór VP9 w WebView oraz cztery klatki H.264 w SurfaceView. W siedmiu próbach WebView potwierdził dekodowanie Opus i oba obrazy w oknie. W pięciu Android potwierdził także aktywność odtwarzacza. W dwóch innych próbach upłynął limit na końcową klatkę, a w jednej na ekranie został przycisk odtwarzania. Synchronizacja pozostaje do sprawdzenia. Fabryczny dekoder sprzętowy odtworzył klatki H.264. Na tablecie sprawdzono też programowy dekoder z Androida 17. Brakuje testu akceleracji w nowym systemie. |
| Aparaty | 🟡 Częściowo | W QEMU [Camera2](#aparaty) zaliczył pięć sesji w jednym rozruchu. Działały seria YUV, zdjęcie JPEG, ciągły podgląd, jednoczesny odbiór obu formatów i sprawdzenie pikseli okna. Oba fizyczne aparaty są wyłączone w nowym jądrze. Identyfikator tylnej matrycy pozostaje niepotwierdzony. |
| USB i microSD | 🟡 Częściowo | W QEMU dwukrotnie sprawdziliśmy zapis, odczyt po zmianie procesu i usunięcie PNG z Pobranych bez uprawnień do całej pamięci. Druga aplikacja odczytała PNG przez systemowe okno wyboru zdjęć bez prawa zapisu. Android prawidłowo rozliczył miejsce dla czterech plików. Po poprawce trzy katalogi użytkownika mają właściwy identyfikator projektu już przy montowaniu. MediaProvider nie zgłasza dla nich błędów uprawnień. Pozostało ostrzeżenie dla wspólnego katalogu `/storage/emulated`. Po [poprawce MediaProvider](polaroid/README.md#downloads-directory-removal-in-the-android-17-vm) dwukrotnie sprawdziliśmy, że niepusty katalog zostaje, a po opróżnieniu i usunięciu znika z indeksu bez ręcznego skanowania. Pliki pokazały tę samą zawartość co system plików. W QEMU na kontrolerze DW-MMC Android 17 odczytał liczniki karty w dwóch rozruchach. W drugim ustawił też limit pojedynczego żądania discard na 128 MiB. Na laptopie sprawdzono po 31 116 288 sektorów obu obrazów diagnostycznych. W symulacji fabryczny U-Boot poprosił o identyfikator karty w czterech wariantach odpowiedzi. Przy węższym zakresie napięć zakończył próbę wcześniej. W [próbie z wirtualną kartą 512 MiB](polaroid/README.md#public-volume-on-a-disposable-android-17-guest) Android zapisał plik, odmontował kartę i po ponownym montowaniu odczytał identyczne dane. MediaProvider otworzył bazę przy obu montowaniach. Fizyczna karta czeka na test. Na obrazie SD o pojemności 15,93 GB w QEMU Android 17 z nowym jądrem bez automatycznego restartu po awarii dotarł do drugiego etapu `init`. Wszystkie 31 116 288 sektorów obrazu źródłowego pozostały bez zmian. Zmiana pojemności lub identyfikatora partycji danych zatrzymała start przed montowaniem. W QEMU po wyłączeniu i ponownym włączeniu interfejsu USB raporty diagnostyczne przestawały docierać. Po poprawce odbiornik odczytał po dwa pełne raporty przed przerwą i po niej. W 12 testach odbiornik odrzucił sprzeczne raporty z różnych trybów diagnostycznych na jednym połączeniu USB. Po osobnej poprawce jądra testowego w dwóch próbach host ponownie wykrył wirtualne urządzenie USB po rozłączeniu i odebrał oba raporty. Fizycznego rozłączenia kabla jeszcze nie sprawdziliśmy. W QEMU z LVDS wirtualny host wykrył urządzenie USB High Speed. Android potwierdził połączenie i konfigurację USB. Usługa ADB działała z włączonym uwierzytelnianiem. Nie sprawdziliśmy wymiany kluczy ani transferu plików. Przez sterownik `dw_mmc` Android odczytał z obrazu SD cztery partycje, rozpoznał nośnik po UUID i zamontował `/metadata`, `/system` oraz `/data`. Na tym samym modelu kontrolera z wirtualnym OP-TEE i generatorem losowości Android uruchomił Zygote i SurfaceFlinger. Puste gniazdo, eMMC, błędny UUID i za krótka partycja danych zatrzymały rozruch przed montowaniem w osobnych próbach. W symulacji MiniLoader po dwóch rodzajach awarii eMMC uruchomił czwartą kopię U-Boota z SD przy trzech nieczytelnych kopiach. Test zaczyna się z MiniLoaderem już w RAM. Dla obrazów 4 i 8 GiB po braku odpowiedzi eMMC czwarta kopia U-Boota przekazała jądru takie same parametry i drzewo sprzętu jak pierwsza w sprawnym wariancie. Na wirtualnej karcie 8 GiB Android 17 odnalazł partycję startową po UUID, zamontował system i wykonał drugi etap init. W QEMU obrazy 7,40 i 32 GiB doszły do drugiego etapu `init`. PID 1 sprawdza identyfikatory wszystkich czterech partycji. W dwóch osobnych próbach zmiana pojemności o 512 KiB lub jednego bitu identyfikatora partycji danych zatrzymała start przed montowaniem. Na tablecie odczyt przez ADB potwierdził obecność kontrolera microSD `10214000` jako `mmc1`. Android 5.1.1 nie wykrył na nim karty. Przyczyna pozostaje nieznana. |
| Bateria i zasilanie | 🟡 Częściowo | W QEMU ten sam proces Health Androida 17 wykrył odłączenie i powrót zasilania wirtualnego AXP192. Prąd zmienił się z +434 mA na −251 mA i wrócił do +434 mA. Android 17 w QEMU dwukrotnie wyłączył ekran i wrócił do pulpitu. Uśpienie fizycznego układu RK3126 i pobór energii pozostają niesprawdzone. W czterech rozruchach z LVDS sterownik płyty przekazał do BatteryService odczyty z symulowanego AXP192. Android zgłosił ładowanie przy 97% i 4127 mV oraz rozładowanie przy 56% i 3850 mV. W QEMU z LVDS i USB po poprawce SELinux BatteryStats widzi cztery źródła wybudzeń (bateria, zasilacz, USB i przycisk zasilania). Wszystkie liczniki wskazały zero. W dwóch rozruchach starszego obrazu na czterech rdzeniach SELinux zablokował po 40 odczytów do końca raportu baterii. Po dodaniu etykiet wszystkie cztery liczniki były widoczne bez odmów odczytu. Test na komputerze potwierdził blokadę zapisu wszystkich 40 pól. Po symulowanej utracie konfiguracji pomiaru sterownik zgłasza brak danych. Ładowanie i wybudzanie wymagają prób na płycie. |
| Przyciski, czujniki i obrót | 🟡 Częściowo | Po poprawce sterownik rozpoznaje przyciski tak jak fabryczny dla wszystkich 1024 odczytów ADC. W QEMU z wirtualną kartą microSD Android 17 odebrał naciśnięcie i zwolnienie przycisku zasilania przez sterownik GPIO Rockchipa. Sprawdziliśmy też stan spoczynkowy z kartą i bez niej. Przyciski i obrót wymagają próby na tablecie. |
| Chrome i YouTube | ⚪ Nieprzetestowane | Instalator w QEMU obsłużył dwa APK własnej aplikacji z biblioteką ARMv7. WebView odtworzył VP9 z dźwiękiem Opus [z drugiej maszyny przez symulowane Wi-Fi WPA2](polaroid/ram/wifi_guest/peer.md#network-id-and-playback-result). PixelCopy potwierdził obie badane klatki. Test wymagał wydłużenia czasów symulacji radia. Przy domyślnych ustawieniach połączenie się urwało. Chrome i YouTube wymagają osobnej instalacji i testów z internetem, dźwiękiem i streamingiem. |
| Magazyn kluczy Androida | 🟡 Częściowo | W QEMU bez OP-TEE programowe usługi AOSP przeszły przez `earlyBootEnded`, po czym wystartowały Zygote i SurfaceFlinger. W dwóch próbach SurfaceFlinger później się zatrzymał. W jednej z nich Skia nie utworzyła tekstury 384×384 podczas przygotowania shaderów. Po wymianie samej biblioteki EGL na wariant dla Rockchip proces animacji wystartował. Po dalszych poprawkach testowe usługi wystarczyły do rozruchu użytkownika 0. Nie zapewniają sprzętowej ochrony kluczy. W QEMU Linux i OP-TEE skorzystały z adresów kontrolera przerwań zgodnych z RK3126. Testowy KeyMint potwierdził koniec wczesnego rozruchu i przyjął skrót modułów. Diagnostyczny `prng_seeder` z Jitterentropy obsłużył 257 połączeń po 496 bajtów i ponownie zasilił generator po 256 żądaniach. Bez KeyMint `keystore2` zgłasza HARDWARE_TYPE_UNAVAILABLE. Na tablecie z Androidem 5.1.1 sprawdziliśmy tylko czas działania biblioteki. Jakość entropii, dostępność przy starcie i sprzętowy KeyMint wymagają weryfikacji. |
| Pamięć wewnętrzna i odzyskiwanie | 🔴 Błąd na tablecie | eMMC zgłasza błędy odczytu i zapisu. Po poprzednim przejściu przez Loader konieczna była naprawa systemu. Pięć kopii w obszarze rozruchowym odpowiada MiniLoaderowi 2.25. Partycja `backup` zawiera starszą wersję 2.19. W symulacji sprawdziliśmy polecenie MaskROM z komputera, reakcję U-Boota i oba transfery MiniLoadera. W symulacji po dwóch rodzajach awarii kontrolera eMMC MiniLoader zapisał wybór SD i wywołał odczyt U-Boota z karty. W symulacji po braku odpowiedzi eMMC i odrzuceniu trzech kopii U-Boota czwarta zachowała opis 1 GiB RAM. Fabryczne recovery próbuje zamontować `/cache` z opcją `discard` bez opcji `ro`. Oddzielny program diagnostyczny w QEMU odczytał wersję jądra i rozmiar RAM bez montowania pamięci masowej. W symulacji po wyjęciu karty i po dwóch błędach jej odczytu U-Boot wybrał eMMC. Z lokalnych kopii partycji odczytał oba fabryczne obrazy zgodne co do bajtu z plikami odniesienia. W izolowanej maszynie ARM odtworzono i ponownie zweryfikowano 833 wpisy z logicznej kopii danych. Niezależna droga powrotu na tablecie pozostaje niesprawdzona. |

[Dokumentacja portu i odzyskiwania](polaroid/README.md) · [Budowanie i testy AOSP](polaroid/android/README.md) · [Jądro i sprzęt](polaroid/kernel/README.md)

<details>
<summary>Historia prób rozruchu i pomiarów sprzętu do 21 grudnia 2026</summary>

**3. Uruchomić pulpit w QEMU.** Po wybudzeniu i zamknięciu ekranu blokady w testowym systemie bez hasła Android potwierdził widoczne okno Launcher3, aktywny pulpit i narysowany pasek stanu. Działa też widżet wyszukiwania. W osobnej próbie test WebView rozpoczął się po zakończeniu rozsyłania `BOOT_COMPLETED`. W kolejnym rozruchu Launcher3 utrzymał aktywność do końca rozsyłania `BOOT_COMPLETED`. Po nim potwierdzono aktywne okno pulpitu. W próbie z jednym rdzeniem i wcześniej skompilowanym MediaProvider Android ponownie uruchomił Launcher3 po przekroczeniu 10 sekund przy zwalnianiu zasobów APK. W osobnej próbie na jednym rdzeniu system odnotował start usługi gestów, a później aktywności pulpitu. Ekran blokady zasłaniał pulpit i Android nie zapisał czasu pierwszej klatki Launcher3.

**4. Uruchomić nowy system na fizycznej płycie.** W symulacji kod fabrycznego U-Boota odczytał z pamięci laptopa pełne kopie partycji boot (12 MiB) i recovery (32 MiB). Test wykrył przesunięcie i skrócenie danych o sektor. Próba zaczyna się już po starcie U-Boota. W osobnej symulacji polecenie `boot-recovery` z obszaru `misc` skierowało U-Boota do partycji recovery na karcie. Jądro, ramdisk i opis płyty w pamięci emulatora zgadzały się z prywatną kopią. W kolejnym teście kod U-Boota ustawił znacznik recovery w emulowanym rejestrze i przekazał adres opisu płyty w R2. W QEMU fabryczny kod ARM rozpakował jądro recovery. Wszystkie 14 278 840 bajtów zgadzało się z wynikiem niezależnej dekompresji. Ramdisk i opis płyty pozostały nienaruszone. W osobnej próbie jądro włączyło MMU i dotarło do wejścia `start_kernel` z poprawnym identyfikatorem maszyny i adresem opisu płyty. Dalej jądro rozpoznało RK3126 i podzieliło 1 GiB RAM na 512 MiB pamięci bezpośrednio mapowanej i 512 MiB pamięci wysokiej. Po dodaniu wirtualnych rejestrów płyty kod przeszedł inicjalizację kontrolera przerwań i zegarów oraz dotarł do wątku jądra odpowiedzialnego za start systemu. Po odwzorowaniu zegara ekranu i pamięci SRAM fabryczne jądro 3.10 uruchomiło w QEMU diagnostyczny program jako PID 1. Program zamontował `/proc` tylko do odczytu, odczytał wersję jądra i ilość RAM, po czym przeszedł w stan oczekiwania. Próba odbyła się bez podłączonych dysków. W kolejnym teście PID 1 otworzył wirtualną kartę tylko do odczytu i sprawdził wszystkie 512 bajtów pierwszego sektora partycji. Wykrył zmianę jednego bitu w ostatnim bajcie. Po podaniu typu `MMC` zamiast `SD` program zakończył próbę przed otwarciem dysku. Rozruch tabletu z karty i powrót do fabrycznego systemu pozostają niepotwierdzone.

**Odczyt z obrazu karty SD.** Po przeniesieniu w pamięci U-Boot odszukał partycję `boot` i zażądał 17 141 sektorów jądra oraz 3104 sektorów ramdisku. W indeksie zasobów odnalazł też `rk-kernel.dtb` i odczytał 59 sektorów. Wszystkie 29 862 bajty drzewa urządzeń zgadzały się z obrazem przed dostosowaniem do QEMU. W teście z symulowanym kontrolerem trzeci niepełny odczyt zakończył się błędem. Fizyczny kontroler i rozruch z karty pozostają niesprawdzone.

**Przekazanie sterowania do jądra.** Po wyjściu z wirtualnego OP-TEE procesor wykonał 47 instrukcji fabrycznego U-Boota. Emulator Unicorn przejął rejestry i stos. Kod skonfigurował trzy symulowane zegary, przeniósł się pod adres `0x65949000` i przygotował parametry startu Androida. Sprawdzono 2987 poprawek adresów. Przy braku gotowości dowolnego z zegarów kod czekał do końca próby.

W osobnej maszynie QEMU jądro dostało te parametry i adres powrotu `0x6594eb34`. Po rozpakowaniu zachowało identyfikator maszyny 3066 i adres drzewa urządzeń. Z testowym KeyMint uruchomiły się `keystore2`, Zygote i SurfaceFlinger. Tę próbę zakończono przed pulpitem. Część inicjalizacji sprzętu pominięto, a stan OP-TEE nie był przenoszony między emulatorami. Na tablecie trzeba jeszcze sprawdzić start OP-TEE i ochronę pamięci.

Obraz rozruchowy z nowym jądrem mieści się w fabrycznej partycji (11 042 816 z 12 582 912 bajtów). W QEMU z poprawionym SystemUI i bez wirtualnego OP-TEE Android zamontował dane i uruchomił usługi `servicemanager` i `logd`. Bez testowego KeyMint usługa `keystore2` nadal się zatrzymuje. Pakowanie sondy RAM odrzuca jądro z obsługą pamięci blokowej lub MMC. W QEMU sonda uruchomiła trzy interfejsy Binder i zainicjowała restart. W QEMU program startowy ramdysku sprawdził typ karty, nazwy czterech partycji i identyfikator partycji rozruchowej odczytany przez jądro. Zatrzymał start przed montowaniem po wskazaniu eMMC, zmianie jednego bitu UUID w konfiguracji lub zmianie jednego bitu UUID na samej karcie. Przy zgodnych danych Android zamontował system tylko do odczytu, zamontował dane do zapisu i uruchomił Zygote oraz SurfaceFlinger. Próba korzystała z wirtualnego OP-TEE i generatora liczb losowych. Na tablecie rezerwacje RAM dla opisu płyty i ramdysku zgadzają się z symulacją. Po korekcie parametrów startowych Android w QEMU zamontował partycje wirtualnej karty SD. W osobnej próbie z OP-TEE, dwoma rdzeniami i 1 GB RAM system zakończył rozsyłanie `BOOT_COMPLETED` bez restartu Launcher3. Po podtrzymaniu wybudzenia w tej konfiguracji potwierdzono aktywny pulpit i widoczny pasek stanu. W symulacji fabryczny U-Boot odczytał przygotowaną tabelę obszarów RAM. Po usunięciu parametru `mem=1024M` Linux zachował wszystkie 4096 stron poza swoją pamięcią. Na tablecie nie potwierdziliśmy, że wcześniejszy etap rozruchu przekazuje taki podział. Samo wydzielenie 16 MiB nie usunęło awarii `keystore2`. Po dodaniu wirtualnego OP-TEE i testowej usługi KeyMint do symulacji z kodem fabrycznego programu rozruchowego Android zamontował dane i uruchomił Zygote oraz SurfaceFlinger. Ten etap przeszedł także obraz z poprawkami Launcher3 i raportowania błędów. W kolejnej próbie na jednym wirtualnym rdzeniu z układem RAM RK3126 Android uruchomił proces `system_server` po 629 s czasu gościa. Odnotowaliśmy 19 różnych klatek 1024×600. Z prostszą animacją pierwsza próba nie przeszła kontroli stabilności Zygote. W powtórce z trzema różnymi klatkami czas do startu `system_server` wyniósł 328 s. Obciążenie komputera różniło się między próbami. W osobnym rozruchu z kontrolą nośnika, symulowanym zasilaniem i wstępną optymalizacją aplikacji ActivityManager zgłosił gotowość po 508 s. W tej konfiguracji nie potwierdziliśmy jeszcze pulpitu. W nowej próbie z układem pamięci RK3126 i wirtualną kartą SD monitor OP-TEE uruchomił drugi rdzeń. Linux potwierdził oba rdzenie, Android uruchomił Zygote i SurfaceFlinger. Nadal wystąpił błąd ładowania programu diagnostycznego BPF. Na RK3126 trzeba jeszcze sprawdzić magazyn kluczy, start z fizycznej karty i bezpieczny powrót do fabrycznego systemu.

#### Podstawy Androida 17

Dodatkowy test stabilności wykrył przestoje jądra w trzech zapisach rozruchu QEMU. W jednej z prób główny wątek emulatora przestał dostawać czas procesora, choć jeden wirtualny rdzeń nadal pracował. Dopiero po zapytaniu o stan QEMU konsola pokazała ostrzeżenie RCU. Przyczyna pozostaje otwarta.

Po poprawce Android zachował ostrzeżenie o braku statystyk CPU. Do chwili gotowości ActivityManagera starszy obraz zgłosił 303 błędy braku usługi DropBox, a poprawiony ani jednego. Oba używały tego samego jądra w QEMU. W próbie z wirtualną kartą SD i OP-TEE usługa `prng_seeder` zgłaszała brak generatora. Po dodaniu wirtualnego generatora błąd nie powtórzył się do startu SurfaceFlingera. W osobnej próbie bez wirtualnego generatora i monitora OP-TEE nowe jądro pozwoliło otworzyć `/dev/hw_random`, ale `prng_seeder` przekroczył limit czasu inicjalizacji. Fabryczny Android na tablecie nie udostępnia tego urządzenia ani `/dev/tee0`. W dwurdzeniowej próbie z tym jądrem i wirtualnym źródłem losowości odnotowaliśmy 15 transferów. Do uruchomienia SurfaceFlingera usługa `prng_seeder` nie zgłosiła błędu. Sprzętowe źródło losowości na RK3126 pozostaje niepotwierdzone. Po zastąpieniu dwóch dowiązań zwykłymi plikami w kopii obrazu Android uruchomił wszystkie trzy testy BoringSSL dla ARM32. Testy dostawcy, systemu i Conscrypt zakończyły się kodem 0. W kompilacji z poprawkami Launcher3 i raportowania błędów, przygotowanej przed zmianą pakowania BoringSSL, Android odrzucił oba dowiązania. Nowa kontrola obrazu wykrywa ten błąd przed startem. Po poprawce pakowania w nowej kompilacji oba pliki przeszły kontrolę obrazu, a w QEMU wszystkie trzy autotesty zakończyły się kodem 0 bez podmiany plików inicjalizacji. Po przygotowaniu 21 aplikacji z modułów APEX na komputerze ART wykorzystał wszystkie 21 gotowych zestawów. Liczba wywołań dex2oat w tej fazie spadła z 21 do zera. W osobnym porównaniu 98 pakietów na czterech wirtualnych rdzeniach ART wykorzystał również gotowe pliki MidWebProbe. Dzięki temu pominął operację, która w próbie kontrolnej trwała 13,246 s. Nie zmierzyliśmy jeszcze wpływu na cały rozruch. Ustawienie prędkości wirtualnej konsoli PL011 usunęło błąd dzielenia przez zero w jądrze podczas testów klienta OP-TEE i gestu. Powtórka na poprawionej kopii z OP-TEE potwierdziła 97 wyników optymalizacji, inicjalizację pierwszego użytkownika i zakończenie rozsyłania BOOT_COMPLETED. Fabryczny U-Boot przekazał w emulatorze żądanie trybu permissive z Androida 5.1.1. Wariant dla Androida 17 usuwa stare ustawienia z kopii konfiguracji karty SD i przechodzi do drugiego etapu startu z aktywnym SELinux. ARM32, Binder, ART z JIT, montowanie APEX i start usług przy włączonym SELinux. Po dodaniu wirtualnego generatora liczb losowych zniknął błąd otwarcia `/dev/hw_random`. QEMU obsłużyło 15 żądań. Osobno z jądrem dla tabletu i dwoma emulowanymi rdzeniami potwierdzono przesył danych z wirtualnego generatora bez błędu usługi `prng_seeder`.

**Opóźniony start sterownika w QEMU.** Samo istnienie `/dev/hw_random` nie gwarantuje odczytu. Domyślna usługa Androida 17 po pierwszym błędzie przestała obsługiwać klientów. Polaroid ponawia próby co 100 ms przez około 5 s. Klient otrzymał pełną odpowiedź zarówno ze sterownikiem dostępnym od początku, jak i po dołączeniu go po 1,2 s. Przy braku sterownika oba warianty zamknęły połączenie bez danych. Test używa wirtualnego generatora i nie potwierdza działania na RK3126.

**Sterownik Rockchipa w QEMU.** Przy odmowie zasilania i trzech przekroczeniach czasu sterownik zwrócił błędy bez zmiany bufora wyjściowego. Test wykorzystał pamięć RAM zamiast rejestrów układu. Fabryczna konfiguracja tabletu opisuje zegary i ustawienia magistrali, ale nie potwierdza dostępu do generatora. Na płycie pozostaje on wyłączony w konfiguracji portu.

**Kontrola obrazu systemu w QEMU.** Na kopii obrazu dla tabletu potwierdzono, że `init` uruchamia `prng_seeder` z limitem 5000 ms i odstępem 100 ms. Starszy obraz bez tej konfiguracji nie przeszedł kontroli. Z wirtualnym generatorem Android zamontował dane i uruchomił `servicemanager` oraz `logd`. Bez KeyMint nadal zatrzymuje się na `keystore2`.

**Próba sterownika generatora.** W QEMU bez virtio-rng oba uruchomienia `prng_seeder` odczytały po 192 bajty z modelu Crypto v1. W każdej próbie klient usługi dostał 496 bajtów. W jednej z nich sterownik załadował się z opóźnieniem. Test potwierdza działanie kodu odczytu. Dane wytworzył emulator, a dostępność generatora na tablecie pozostaje do sprawdzenia.

#### Pamięć i pliki

W dwóch równoległych próbach z 1 GB RAM i czterema rdzeniami ARMv7 w QEMU [przenieśliśmy inicjalizację synchronizacji zdjęć poza główny wątek](polaroid/android/README.md#optional-picker-startup-experiment-for-android-17) w jednym z obrazów. Pierwsze montowanie pamięci użytkownika w obu przypadkach przekroczyło limit, zanim rozpoczęła się inicjalizacja synchronizacji. Usługa pamięci połączyła się po 70,4 s w próbie kontrolnej i po 98,9 s w zmienionym obrazie. W obu próbach upłynął też limit powiadomienia o stanie woluminu podczas otwierania baz odzyskiwania. [Porównanie etapów startu](polaroid/README.md#mediaprovider-on-the-four-core-lvds-guest) nie potwierdziło przyspieszenia.

Obie wersje ukończyły rozruch i po wybudzeniu pokazały pulpit Launcher3. W kolejnym eksperymencie [otwieramy trzy bazy równolegle](polaroid/android/leveldb/README.md). Testy na komputerze potwierdziły, że po błędzie jednej bazy Android może otrzymać informację o niepowodzeniu, a kolejna próba otwiera tylko brakującą bazę.

W próbie z równoległym otwieraniem baz w QEMU usługa połączyła się po 47,6 s. Pierwsze montowanie przekroczyło limit, drugie przerwał błąd startu FUSE, a trzecie pozwoliło zamontować pamięć. Android zgłosił gotowość baz po 19,356 s przygotowania, już po upływie limitu powiadomienia.

Po [wydłużeniu oczekiwania na start FUSE](polaroid/android/fuse-start/README.md) Android zakończył rozruch, ale pierwsze dwie próby montowania nadal przekroczyły limit czasu. Przy drugiej próbie od uruchomienia wątku FUSE do upływu limitu usługi pozostało 1,791 s. Przygotowanie baz trwało 44,583 s. W osobnym teście na komputerze odtworzyliśmy i [poprawiliśmy błąd zapamiętywania gotowości bazy po odłączeniu pamięci](polaroid/android/leveldb/README.md#detach-during-a-recovery-store-open).

**Kompilacja MediaProvider.** W dwóch rozruchach Androida 17 w QEMU porównaliśmy te same 98 pakietów. ART rozpoznał plik ODEX usługi pamięci z filtrem `verify` w pierwszym obrazie i `speed` w drugim. W obu pominął ponowną kompilację usługi. [Porównanie](polaroid/README.md#media-boot-comparison) obejmuje też czas od pierwszego żądania pamięci. Przy `verify` usługa połączyła się po 155,5 s, a przy `speed` po 86,1 s. Liczba przekroczeń czasu montowania wyniosła odpowiednio trzy i dwa. W obu próbach upłynął też limit powiadomienia o zmianie stanu. Po jednym rozruchu każdego wariantu na obciążonym komputerze nie można przypisać różnicy samej kompilacji.

**Blokada przy starcie ekranu.** W [pomiarze WindowManagera](polaroid/android/fuse-start/#rotation-during-overlapping-service-starts) w QEMU wysłanie konfiguracji zajęło 60,55 s mimo braku zmiany orientacji. Wątek zużył 0,59 s procesora podczas całego okresu blokady. Dwie próby montowania pamięci przekroczyły limit, trzecia się powiodła. Trwa ustalanie, na co czekał wątek.

**Ponowna próba montowania.** W [teście kodu usług Androida 17](polaroid/android/fuse-start/#retry-after-a-bind-timeout) po przekroczeniu czasu oczekiwania na połączenie system odrzucał tę samą sesję jako duplikat. Poprawka zwalnia rezerwację, jeśli żądanie nie zostało wysłane. Test JDK potwierdził ponowne użycie identyfikatora oraz ochronę nowszej sesji. W QEMU po dwóch przekroczeniach limitu trzecia próba uruchomiła FUSE. Pamięć była gotowa po 73,27 s od pierwszego żądania. Po rozruchu aplikacje odczytały i usunęły testowy PNG. Wynik nie rozstrzyga, czy poprawka skraca rozruch.

**Uruchomienie MediaProvider.** W [pomiarze ośmiu etapów](polaroid/android/fuse-start/#timing-mediaprovider-startup) na czterech wirtualnych rdzeniach ARMv7 pierwsza próba montowania przekroczyła limit. Z 6,56 s inicjalizacji usługi 3,10 s zajęło przygotowanie mechanizmu wyboru zdjęć i obsługi ich adresów. Przy ponownej próbie wątek FUSE wystartował 42,71 s po pierwszym żądaniu. Po zakończeniu rozruchu aplikacja odczytała przez systemowy selektor wszystkie 57 600 pikseli PNG. Aplikacja źródłowa otworzyła plik w nowym procesie i usunęła go. Po odroczeniu kompilacji wzorców dla starszych aplikacji [w kolejnym rozruchu](polaroid/android/fuse-start/#legacy-projection-patterns-during-provider-class-loading) pamięć była gotowa po 42,07 s wobec wcześniejszych 52,62 s. Dwie próby nie wystarczają do przypisania różnicy tej zmianie. Pierwsze żądanie nadal przekroczyło limit, tym razem 1,04 s przed dołączeniem dostawcy. Test wyboru, odczytu i usunięcia pliku ponownie przeszedł.

**Pierwsze otwarcie bazy MediaProvider.** Pozostajemy przy oryginalnym sposobie zapisu LevelDB. [Wariant eksperymentalny](polaroid/android/leveldb/#first-manifest-reuse) oszczędził jedno wywołanie `fdatasync`, ale po uszkodzeniu jednego bitu w ostatnim rekordzie obie wersje biblioteki odmówiły otwarcia bazy. Przy oryginalnym zapisie baza otworzyła się po takim samym teście. Próba dotyczyła kopii na komputerze. W QEMU z poprawką otwieranie trzech baz zajęło 19,1 s i przekroczyło limit powiadomienia o stanie pamięci.

**Czas otwierania pamięci w Androidzie 17.** W QEMU w wersji kontrolnej otwarcie trzech baz po ponowieniu montowania trwało 15,4 s. W osobnej próbie z pomiarem CPU trwało 13,6 s. Każdy wątek przez ponad 95% czasu czekał na wykonanie lub zakończenie operacji. Obie próby przekroczyły limit powiadomienia o stanie pamięci. [Nowy wariant tworzenia pustej bazy](polaroid/android/leveldb/#single-initial-manifest) na komputerze zmniejszył liczbę synchronizacji z sześciu do trzech i przeszedł testy przerwanego zapisu. Na Androidzie po zmianie udało się wybrać zdjęcie, odczytać je w drugiej aplikacji z uprawnieniem tylko do odczytu i usunąć w aplikacji źródłowej. Powiadomienie o stanie pamięci nadal przekroczyło limit. Dwa pomiary różniły się o 105 ms, więc tej próby nie używamy do oceny przyspieszenia.

**Powtórzenie na czystej kopii obrazu.** Otwarcie trzech baz zajęło 7,79 s wobec 15,41 s w próbie kontrolnej. W obu rozruchach dwie wcześniejsze próby montowania przekroczyły limit. Od pierwszego żądania montowania do potwierdzenia gotowości baz upłynęło 150,36 s wobec 152,97 s w próbie kontrolnej. Pojedyncze porównanie w QEMU nie wystarcza do oceny czasu rozruchu na tablecie.

**Synchronizacja plików.** W [osobnym teście oryginalnej biblioteki](polaroid/android/leveldb/#timing-file-synchronization-during-open) otwarcie trzech baz w QEMU zajęło 15,76 s. Każdy z trzech wątków spędził od 65% do 89% czasu otwierania swojej bazy w funkcji synchronizacji plików. Pomiar obejmuje oczekiwanie na procesor w emulatorze.

**Wcześniejsze pomiary pamięci i plików.** W jednym z pomiarów QEMU dwie próby montowania zawiodły. Usługa połączyła się po 78,9 s, ale po 94,6 s upłynął limit powiadomienia. W poprzednim pomiarze trzy próby montowania zakończyły się przed pierwszym zarejestrowanym połączeniem z usługą pamięci (109,2 s od pierwszego żądania). Podczas startu MediaProvider wątek systemowy czekał 15,6 s na blokadę zajętą przez obsługę obrotu ekranu. Wątek FUSE wystartował po 110,8 s. Później upłynął limit powiadomienia o stanie woluminu. W tej próbie QEMU potwierdził aktywny pulpit i ciągłość usług audio mimo błędów montowania. We wcześniejszej próbie dwurdzeniowej MediaProvider działał bez restartu do wyświetlenia pulpitu, ale test zakończył się błędem. Dwa razy upłynął limit czasu montowania i raz limit powiadomienia o zmianie stanu. Wcześniej na jednym rdzeniu trzy próby montowania przekroczyły limit czasu. Po przejściu ze stanu `CHECKING` do `MOUNTED` powłoka Androida zapisała, odczytała i usunęła plik w Download. Do zakończenia tej próby MediaProvider zachował ten sam PID. Zmiana identyfikatora projektu dla katalogu głównego użytkownika zakończyła się błędem uprawnień. Dla czterech nowych plików testowych w Download rekordy ext4 miały prawidłowe identyfikatory projektu dla TXT, MP3, MP4 i JPG. Pozostaje sprawdzić naliczanie zajętego miejsca po restarcie. **W pierwotnej próbie z jedną kolejką na jednym rdzeniu** nie potwierdziliśmy zakończenia rozsyłania `BOOT_COMPLETED` w ciągu 45 minut. MediaProvider przestał odpowiadać. Android uruchomił go ponownie. Po przekroczeniu limitu czasu montowania system ostatecznie zgłosił pamięć współdzieloną jako zamontowaną. W obu próbach z OP-TEE i 1 GB RAM Android zakończył rozruch z aktywnym pulpitem. Przy domyślnych ustawieniach ART system zamknął 38 procesów z powodu presji pamięci, przy mniejszej stercie 30. Tylko w pierwszej próbie zaobserwowaliśmy restart klawiatury. Czas obserwacji i obciążenie komputera różniły się, więc pozostawiliśmy domyślne ustawienia. W próbie z 768 MiB zRAM dostawca treści przestał odpowiadać i Android ponownie uruchomił SystemUI przed testem strony. Nie ustalono związku z rozmiarem zRAM. W osobnej próbie jądro z opisem płyty 1 GiB zarządzało 960 856 KiB przed inicjalizacją przerwań. Ilość pamięci dostępnej dla aplikacji na tablecie wymaga pomiaru. Android wykorzystał przygotowane wcześniej pliki 21 aplikacji. Obsługa 97 pakietów przy pierwszym starcie trwała 97 s wobec 534 s w próbie bazowej. Obciążenie laptopa było różne. Przy wymianie SystemUI w kopii ext4 uszkodziły się 22 inne pliki ODEX. Po rozdzieleniu bloków w dwóch nowych kopiach kontrola wszystkich 2709 plików wykazała wyłącznie zaplanowane zmiany.

#### Grafika i pulpit

**Sterowanie ekranem w QEMU.** Po przyznaniu usłudze SurfaceFlinger odczytu pliku `display-subsystem/uevent` usługa zatrzymywała kontrolę nad `card0`. Android zgłaszał włączony ekran, choć kompozytor nie mógł podłączyć panelu. Po poprawce Mesa kompozytor przejął kontrolę i podłączył LVDS w obu próbach, z dodatkowym uprawnieniem i bez niego. Kontroler w obu maszynach pokazał zmieniające się klatki 1024×600. Na tablecie trzeba to sprawdzić osobno z Mali-400.

Po powtórzeniu trzech prób z poprawionym kompozytorem i wirtualnym węzłem renderowania Android zakończył rozsyłanie `BOOT_COMPLETED` dla użytkownika 0. We wszystkich trzech próbach potwierdziliśmy aktywne okno Launcher3 przed zakończeniem rozsyłania i po nim, trzy zmiany jasności i start WebView. Android zgłosił włączenie ekranu po 395–403 s w QEMU. To pomiar na jednym emulowanym rdzeniu.

W QEMU na ARM sprawdziliśmy wymianę obrazu między dwoma osobnymi urządzeniami VKMS. Proces bez dostępu do kontrolera ekranu zapisał obraz przez Mapper5, a drugi proces potwierdził zgodność wszystkich 614 400 pikseli oraz bufora 1×1. Test przeszedł też z metadanymi Androida w DMA heap i memfd. W kolejnych trzech próbach w QEMU sterownik Rockchip przydzielił bufor, a klient VKMS zapisał obraz. Odczyt wszystkich pikseli przeszedł bez metadanych i z obiema wersjami metadanych. Na tablecie trzeba jeszcze sprawdzić import przez sterownik Lima i wyświetlanie obrazu na panelu.

W czterech próbach na jednym wirtualnym rdzeniu Launcher3 zakończył pracę przy tworzeniu cienia ikony po błędzie odczytu obrazu przez HWUI. Wszystkie cztery próby zakończyły się przed odtwarzaniem filmu. Użyłem w nich jądra i biblioteki graficznej bez wirtualnego węzła renderowania. Wyników nie można porównywać z wcześniejszym testem kompozytora, który korzystał z tego węzła. W teście Kotlin po braku obrazu cień został narysowany programowo, a przy kolejnym wywołaniu znów wybrano renderowanie sprzętowe. W osobnej próbie bez węzła renderowania przebudowany Launcher3 po błędzie odczytu obrazu uzyskał aktywne okno. Później HWUI przerwał proces przy rysowaniu bez powierzchni. Ta próba nie potwierdziła stabilności pulpitu.

**Tablet, Android 5.1.1** — w dwóch próbach Mali-400 MP wyrenderował poza ekranem po dwie różne klatki 1024×600. W każdej próbie zgadzało się 1 228 800 pikseli RGBA. Liczniki przerwań GP i PP wzrosły po dwa, licznik MMU pozostał na zerze. Dla Androida 17 powstał wariant biblioteki, w którym Rockchip przydziela pamięć obrazu, a aplikacje otwierają ją przez sterownik Lima. W teście ARM z wirtualnym sterownikiem VKMS aplikacja odczytała i zmieniła piksele 1024×600 i 1×1 bez dostępu do sterowania ekranem. Wariant dla tabletu zgodnie z oczekiwaniem odrzucił VKMS. Test na Mali-400 pozostaje otwarty. **Android 17 w QEMU** — Przy konfiguracji pierwszego ekranu Android dwukrotnie zgłosił brak usługi użytkowników. Poprawkę sprawdziliśmy na komputerze. Pozostaje test w Androidzie. W pierwszej próbie z OP-TEE po wybudzeniu aktywny pozostał panel powiadomień. W kolejnej próbie aktywne było pierwotne okno Launcher3. W QEMU działa programowe renderowanie 1024×600. W pełnej kopii obrazu z diagnostycznym KeyMint sterownik Lima nie obsłużył wirtualnego ekranu. Po podmianie czterech bibliotek wyłącznie w kopii QEMU odnotowaliśmy co najmniej 13 różnych klatek podczas animacji startowej. Test nie obejmuje fizycznego GPU. W teście EGL zgadzało się 6 144 000 pikseli w 10 klatkach. W jednej próbie przy otwarciu WebView zabrakło pamięci i Android zamknął pulpit. W kolejnej ten sam proces Launcher3 wrócił na pierwszy plan po teście strony. Na dwurdzeniowym modelu płyty z jądrem dla tabletu i testowym obrazem systemu starszy Launcher3 trzykrotnie uległ awarii. Po poprawce i wydłużeniu oczekiwania na ekran blokady Android odtworzył aktywność pulpitu w tym samym procesie. Po zakończeniu rozsyłania `BOOT_COMPLETED` okno Launcher3 miało fokus, a pulpit i pasek stanu były widoczne według Androida. W osobnej próbie z jednym wirtualnym CPU, microSD i Bluetooth H5 proces Launcher3 zakończył się po przekroczeniu 10 s w `ApkAssets.finalize()`. System uruchomił go ponownie. Po zmianie ustawień sterty ART ten sam limit przekroczył proces systemowy. W próbie z poprawionym SystemUI znów przekroczył go Launcher3. W kolejnej próbie z dwoma rdzeniami, układem RAM RK3126 i wirtualną kartą ten sam proces Launcher3 przejął sterowanie po wybudzeniu. Pasek stanu był widoczny. Fizyczny panel czeka na test. Fabryczny sterownik zgłasza zasilanie o nazwie `vdd_logic` jako wyłączone z zakresem 1,8–3,3 V. Konfiguracja GPU wymaga 1,2 V. Przed włączeniem GPU trzeba ustalić, który układ faktycznie je zasila.

#### Głośniki, słuchawki i mikrofon

Podczas testu WebView na jednym wirtualnym rdzeniu `audioserver` przekroczył limit 5 s przy pobieraniu listy portów audio. Android uruchomił go ponownie przed odczytem pierwszej klatki VP9. Nowa kontrola wykryła restart. W kolejnej próbie z USB rozruch, obie kontrole pulpitu i zmiany jasności przeszły pomyślnie. Po starcie WebView pobieranie listy portów ponownie przekroczyło limit (5042 ms), a proces audio dostał sygnał SIGABRT. We wcześniejszej próbie na dwóch rdzeniach usługi audio działały do końca filmu. We wszystkich tych próbach nagranie było wyciszone.

**Restart dźwięku w QEMU.** W próbie na dwóch rdzeniach podczas uruchamiania WebView usługa `audioserver` przekroczyła limit 5 s przy pobieraniu listy portów. Android zgłosił 5,443 s i ponownie uruchomił usługę. W tym samym przebiegu proces obsługujący pobieranie plików przestał odpowiadać jeszcze przed uruchomieniem odtwarzacza. Nie ustaliliśmy, czy te błędy spowodowały przekroczenie czasu testu VP9.

**Optymalizacja listy portów audio.** W kompilacji ARMv7 zmniejszyliśmy ramkę stosu funkcji `listAudioPorts` z 11 112 do 64 bajtów. W teście pięciu portów na komputerze liczba alokacji wektora spadła z czterech do jednej. Wyniki i kolejność portów pozostały zgodne. W próbie z poprawką usługa audio ponownie się zrestartowała. Tym razem przekroczyła limit 5 s przy ustawianiu głośności, jeszcze przed uruchomieniem filmu. W osobnej próbie WebView na pierwotnej bibliotece po 6,45 s obsługi żądania próbka stosu wskazała pierwszą instrukcję funkcji menedżera portów. Limit obejmuje też obsługę żądania przez Binder i oczekiwanie na blokadę. W dwóch próbach z poprawką i bez animacji startowej usługa ponownie przerwała pracę przy pobieraniu listy portów po 5,03 i 5,18 s. W obu zrzutach wątek obsługiwał już pętlę Bindera. [Pomiar czterech etapów żądania](polaroid/android/README.md#timing-audio-port-queries-in-the-vm) pokazał w pierwszym wywołaniu po starcie 9,039 ms po skopiowaniu portów, w tym 3,231 ms pracy procesora. W osobnej próbie ten sam wątek przekroczył limit przy rejestracji klienta i pobieraniu portów. Usługa audio uruchomiła się ponownie.

Pakiet audio ARMv7 z obsługą wbudowanego mikrofonu przeszedł weryfikację podpisów i SELinux. Na symulowanym mikserze sprawdziliśmy jednoczesne włączenie wejścia i wyjścia oraz wyłączenie mikrofonu bez przerwania odtwarzania. Sterownik kończy reset kodeka przed udostępnieniem karty dźwiękowej. W testach wykrył symulowane błędy we wszystkich 22 krokach włączania i 16 krokach wyłączania. W QEMU po załadowaniu modułu przeszła próba wirtualnej pętli audio przy 44,1 i 48 kHz. W pełnym Androidzie w QEMU sprawdziliśmy wcześniejszy pakiet APEX z wyborem głośnika lub słuchawek. Obie usługi HAL i audioserver działały bez zaobserwowanego restartu aż do potwierdzenia aktywnego pulpitu. Test nie obejmował fizycznego miksera. Na tablecie z fabrycznym Androidem strumienie ciszy 44,1 i 48 kHz uruchomiły wyjście stereo 44,1 kHz. W kolejnych dwóch próbach na tablecie regulator LDO2 i GPIO 30 były aktywne we wszystkich 90 próbkach podczas odtwarzania i wróciły do spoczynku. W emulatorze ARM fabryczny sterownik stosował tę samą sekwencję dla głośnika i słuchawek bez mikrofonu. Pozostaje sprawdzić wyciszenie głośnika po włożeniu wtyczki. Jakość dźwięku pozostaje niesprawdzona. W próbie z OP-TEE po zakończeniu rozruchu proces `audioserver` przerwał pracę (SIGABRT) i wystartował ponownie. W kolejnej próbie ze standardowym pakietem do chwili kontroli pulpitu nie wykryto restartu żadnej z trzech usług audio. W QEMU po poprawce wejścia AudioRecord odebrał 100 ze 100 znaczników w kolejności, bez powtórzeń i błędów odstępów. Wcześniej odebrał 21. Stałe opóźnienie 480 s nie zapobiegło przekroczeniom czasu. Po zakończeniu rozruchu i spadku obciążenia procesora kolejna próba dała 100/100 bez przerw. Osobno Android odtworzył wszystkie 100 znaczników stereo. Przerwa wystąpiła 1,04 s po zakończeniu sygnału. W dwóch kolejnych rozruchach Android ponownie uruchomił usługę audio po przekroczeniu limitu 5 s przy pobieraniu listy portów i ustawianiu głośności. Podczas wybudzania w teście dotyku operacja `setParameters` trwała 5,56 s. Android ponownie uruchomił `audioserver` i obie usługi HAL. Przy wybudzeniu opóźnionym o 100 s i dodatkowym logowaniu operacja przy włączaniu ekranu trwała 1,216 s. Do kontroli pulpitu żadna z trzech usług nie zrestartowała się. W kolejnej próbie z obrazem dla tabletu w QEMU pulpit zadziałał, ale limit 5 s dla `setParameters` znów został przekroczony (6,016 s). Jądro zgłosiło też opóźnienia obsługi timera. Z włączonym aktywnym oczekiwaniem rdzeni w QEMU system zakończył rozruch i wybudził pulpit bez tych ostrzeżeń i bez restartu audio. W kolejnej kompilacji z tym samym ustawieniem po wygaszeniu ekranu wywołanie `setParameters` przekroczyło 5 s i Android ponownie uruchomił `audioserver`. Ponownie wystartowała też główna usługa HAL audio. Oba wirtualne rdzenie dzieliły jeden procesor logiczny komputera. Po przydzieleniu dwóch procesorów logicznych wszystkie trzy procesy audio przetrwały do powrotu pulpitu. Jądro zgłosiło jednak trzy przestoje RCU, w tym brak wybudzenia przez timer. Pojedyncza próba nie rozstrzyga przyczyny wcześniejszego restartu. W trzech kolejnych próbach na czterech rdzeniach po starcie WebView usługa audio przekroczyła 5 s przy pobieraniu listy portów i dostała sygnał SIGABRT. W każdej próbie jądro odnotowało dla tego wątku 11 lub 12 odczytów stron wymagających operacji wejścia/wyjścia (major faults). W kolejnym pomiarze podczas startu WebView odczyt portów trwał 4,41 s wewnątrz usługi. Wątek czekał na procesor przez 42 ms. Limit 5 s obejmuje też obsługę żądania poza tym pomiarem. W pierwszej próbie z trzema bibliotekami audio przypiętymi w RAM (1,26 MiB) odczyt trwał 0,79 s. Usługi audio dotrwały do pierwszej klatki wyciszonego filmu VP9 bez restartu. Mimo poprawnych kolorów w Canvas wszystkie 60 odczytów okna przez PixelCopy zwróciło niezgodne kolory. W powtórce z tymi samymi bibliotekami odczyt portów trwał 2,78 s wewnątrz usługi, ale całe żądanie przekroczyło limit 5 s. Android uruchomił ponownie usługę audio i oba moduły HAL przed pierwszą klatką. Samo przypięcie bibliotek nie wystarcza. Moduł ARM dla RK3126 zawiera nazwy ustawień z fabrycznego miksera. W symulacji sterownik anulował opóźnione operacje przed uśpieniem i wyłączeniem. Fabryczny Android zgłasza profil słuchawek, ale nie potwierdzono wykrywania wtyczki. Głośniki, słuchawki i mikrofon na tablecie wymagają testów.

#### Wi-Fi i Bluetooth

**Aktywność sieci.** W Androidzie 17 usługa `netd` nie mogła ustawić licznika bezczynności dla Wi-Fi. Po [poprawce jądra](polaroid/kernel/README.md#android-network-activity-events) test na ARM w QEMU potwierdził zgłaszanie bezczynności i wznowienia ruchu IPv4 oraz IPv6. Test korzystał z interfejsu lokalnego. W pełnym Androidzie 17 w QEMU `netd` dodał i usunął licznik dla `wlan0` bez błędu. Odbiór poszczególnych zdarzeń przez framework wymaga potwierdzenia.

**Alert transferu.** Po [dostosowaniu quota2 do ARMv7](polaroid/kernel/README.md#android-global-transfer-alert) Android 17 w QEMU ustawił i ponownie skonfigurował alert 2 MiB. W oddzielnym teście biblioteka Androida odczytała zdarzenia po osiągnięciu limitu IPv4 i przekroczeniu limitu IPv6. Potwierdzenie odbioru alertu przez usługi systemowe podczas rzeczywistego transferu nadal wymaga testu.

**Wykrywanie kontrolera Bluetooth.** Po błędzie ponownego zapytania o listę kontrolerów warstwa Androida mogła błędnie wybrać urządzenie numer zero. [Poprawka](polaroid/android/README.md#waiting-for-a-missing-controller-on-armv7) przeszła 10 prób na lokalnych gniazdach. W QEMU obie wersje symulowanego kontrolera VQ0 przeszły po dwa resety HCI i próby przesyłania danych ACL. Parowanie i dźwięk Bluetooth wymagają testu na tablecie.

**Potwierdzenia Bluetooth.** W symulacji ARMv7 bazowy sterownik Realtek nie wykrył 16 błędnych odpowiedzi przy przesyłaniu firmware. [Opcjonalna poprawka](polaroid/kernel/README.md#bluetooth-firmware-fragment-replies) zatrzymuje transfer po błędnej odpowiedzi. Przeszła wszystkie 26 prób dla dwóch długości firmware VQ0 i dziewięć dodatkowych prób numeracji fragmentów. W QEMU obraz microSD z poprawką załadował moduły radiowe i dotarł do drugiego etapu `init`. Format odpowiedzi fizycznego kontrolera wymaga sprawdzenia przed włączeniem poprawki na tablecie.

**Wspólny obraz Wi-Fi i Bluetooth.** Opcja `--radio` w `build-sd.sh` łączy dziesięć poprawek Wi-Fi z dwiema poprawkami Bluetooth H5. W poprzednim teście sześć modułów sterujących radiem w obrazie SD było identycznych z tymi użytymi w QEMU. W symulacji sterownik przesłał 22 071 bajtów w 88 fragmentach dla ROM 0 i 24 087 bajtów w 96 fragmentach dla ROM 1. Symulator potwierdza odbiór danych bez wykonywania firmware’u. Wersja ROM tabletu i parowanie z urządzeniami pozostają do sprawdzenia.

**Kompilacja sterownika.** Opcja `--wifi` w `build-sd.sh` nakłada dziesięć poprawek na prywatną kopię źródeł i buduje RTL8723BS razem z jądrem. Narzędzie `check_wifi_sd.py` porównuje jądro i cały ramdysk rozruchowy z gotowym obrazem karty przed testami ARMv7. W symulacji ARMv7 sprawdziliśmy 18 przypadków powiadomień o połączeniu i roamingu, 12 scenariuszy wyboru sieci i ponawiania połączenia, 19 scenariuszy skanowania, 7 błędów rejestracji i 8 błędów wybudzania.

**Start Wi-Fi przy braku pamięci.** W symulacji ARMv7 sterownik zgłaszał gotowość mimo pominięcia ustawienia trybu stacji, punktu dostępowego lub sieci ad hoc. Po [poprawce](polaroid/kernel/README.md#rtl8723bs-operating-mode-at-hardware-initialization) każdy z trzech trybów trafił do funkcji ustawiającej rejestr przed zgłoszeniem gotowości. Przeszły 34 testy modułów z obrazu SD. Pozostaje sprawdzić radio na tablecie.

**Rozłączanie Wi-Fi przy braku pamięci.** W teście ARMv7 poprzedni sterownik pomijał bezpośrednią obsługę rozłączenia po błędzie przydziału pamięci. Gdy wątek obsługujący kolejkę porzucał polecenie, sterownik zatrzymywał w pamięci polecenie i jego parametry. Po poprawce bezpośrednie wywołanie używa stosu, a obsługa błędu kolejki zwalnia oba obiekty. W QEMU obraz z poprawką załadował sterowniki i dotarł do drugiego etapu Android `init`. W tej wersji obrazu przeszły 22 testy ARMv7 modułów Wi-Fi i Bluetooth. Te próby dotyczą sterowników płyty. Nie wyjaśniają rozłączeń w osobnym teście wirtualnego radia.

**Zmiana trybu Wi-Fi.** W emulacji ARMv7 sterownik RTL8723BS zachowuje połączenie po odmowie przyjęcia polecenia rozłączenia przy zmianie trybu stacji lub ad hoc. Po usunięciu błędu można ponowić zmianę. Sprawdziliśmy dziewięć takich prób i odmowę przejścia w tryb monitora. Wszystkie dziesięć przypadków wykryło błąd przed poprawką i przeszło po niej. Próby na fizycznym radiu pozostają do wykonania.

**Ponawianie zmiany sieci.** W sześciu próbach ARMv7 sterownik rozpoczynał zmianę sieci mimo odrzucenia polecenia rozłączenia. Po poprawce zachował stan bieżącego połączenia i jego zasoby. Sprawdziliśmy brak pamięci przy obu przydziałach i odmowę kolejki, zarówno przy wyborze z gotowej listy sieci, jak i po zakończeniu skanowania. Po usunięciu błędu ten sam adapter ponownie zlecił połączenie. Na nowym obrazie SD przeszły 24 testy modułów Wi-Fi i Bluetooth. Utrzymanie transmisji podczas zmiany sieci wymaga próby na tablecie.

**Wi-Fi bez usługi producenta.** W osobnej próbie bez `IWifi` Android 17 po rozruchu uzyskał adres przez DHCP, odebrał odpowiedź na ping i pobrał dane przez HTTP z drugiej maszyny ARM. Wirtualna stacja pozostała połączona przez ponad pięć minut. Dwie inne próby zakończyły się rozłączeniem.

**Bluetooth i piny płyty.** Symulowany Bluetooth H5 pozostał w stanie ON po rozruchu. W dwóch innych próbach usługa Bluetooth przekroczyła limit 10 s i zatrzymała start Androida w QEMU. W osobnym teście bez kontrolera obciążenie głównego wątku usługi Bluetooth spadło z 83,8% do 0,09% rdzenia. Sterownik H5 wykrył 20 symulowanych awarii przy starcie i 16 przy usypianiu lub wznawianiu. W konfiguracji Wi-Fi usunęliśmy konflikt z linią sterowania głośnikiem GPIO 30. Na tablecie z Androidem 5.1.1 dwukrotnie potwierdziliśmy wykrycie układu SDIO i przypisanie RTS do Bluetooth. W spoczynku sterownik raportował stan wysoki RTS. Do sprawdzenia pozostaje impuls RTS przy włączeniu.

**Powiadomienia Wi-Fi.** W próbie ARMv7 sterownik przekazywał do Linuksa 10 bajtów zamiast 8, przez co lista parametrów zaczynała się dwa bajty przed nazwą sieci. Po poprawce wszystkie 18 prób połączenia i roamingu przekazało właściwe zakresy danych, również przy braku pamięci na kopię ramki. Osobno sprawdziliśmy, że sterownik odróżnia nieudaną próbę od utraty połączenia. Odbiór tych zdarzeń przez Androida na tablecie pozostaje do sprawdzenia.

**Wybór sieci Wi-Fi.** W teście ARMv7 z profilem WPA2 sterownik wybrał zabezpieczony punkt dostępowy mimo silniejszego sygnału otwartej sieci o tej samej nazwie. Po ośmiu różnych odmowach ponowienie próby na tym samym adapterze doprowadziło do wysłania polecenia połączenia do symulowanego radia. Test nie obejmował uwierzytelnienia z routerem.

**Skanowanie Wi-Fi.** Po poprawce RTL8723BS zgłasza błąd, gdy radio nie może się wybudzić. W testach ARMv7 sterownik przekazał do kolejki dokładnie pięć i czternaście wskazanych kanałów, zachował flagę skanowania pasywnego i pominął kanały wyłączone. Kolejne żądanie nie nadpisało trwającego skanowania. Wynik dotyczy poleceń sterownika. Do potwierdzenia wykrywania sieci na tablecie potrzebny jest test z punktem dostępowym.

**Rejestracja Wi-Fi.** W sterowniku RTL8723BS na ARMv7 wymusiliśmy siedem błędów podczas uruchamiania interfejsu. Wcześniej sześć prób kończyło się nieprawidłowo. Po poprawce sterownik przerwał start i zwolnił zasoby we właściwej kolejności we wszystkich siedmiu próbach. Prawidłowy start w symulacji też przeszedł. Wykrycie fizycznego układu pozostaje do sprawdzenia.

**Rozruch z obrazu SD w QEMU.** Android 17 załadował sześć modułów we właściwej kolejności przed potwierdzeniem identyfikatora partycji startowej. Potem przeszedł do drugiego etapu `init`. Z gotowego obrazu odczytaliśmy 13 plików i powtórzyliśmy na zawartym w nim sterowniku ARMv7 testy rejestracji, wybudzania i ustawiania adresu MAC. Interfejsy SDIO i UART radia pozostały wyłączone. Połączenie z siecią i parowanie Bluetooth nadal wymagają sprawdzenia na tablecie.

**Adres Wi-Fi.** W teście ARM sterownik przed pierwszym otwarciem interfejsu przekazał ten sam adres MAC do Linuksa i do sześciu symulowanych rejestrów radia. W sześciu próbach odmowy zachował poprzedni adres. Losowanie adresu przez Androida nadal wymaga integracji.

**Wybudzanie Wi-Fi.** Moduł RTL8723BS z Linuksa 7.3.9 zgłaszał sukces mimo błędów uruchomienia magistrali, przerwania i interfejsu. Po poprawce w każdej z ośmiu prób sterownik zgłosił błąd i odmówił otwarcia wyłączonego interfejsu. Po usunięciu przyczyny kolejny cykl uśpienia i wybudzenia przeszedł. Test wykonywał kod ARM z symulowanym kontrolerem i wątkami. Ponowne połączenie z siecią na tablecie wymaga osobnego testu.

W czterordzeniowym QEMU podczas kończenia rozruchu kod Bluetooth przekroczył limit 10 sekund. Proces `system_server` zakończył się przed uruchomieniem testu HTTP w WebView. Kontrola logów rozpoznaje ten błąd. Przy ponownym rozruchu tego samego obrazu błąd nie wystąpił. Przyczyna opóźnienia pozostaje otwarta.

W sterowniku Bluetooth na ARM sprawdziliśmy 14 przypadków błędnej konfiguracji UART. Po poprawce sterownik przerywa start po odmowie ustawienia parzystości lub braku prędkości początkowej. Gdy nie udaje się przełączyć na 1,5 Mb/s, nie wysyła firmware. W QEMU obie symulowane wersje ROM przyjęły komplet danych i odebrały reset HCI. Fizyczny kontroler pozostaje do sprawdzenia pod Androidem 17.

[Diagnostyka pinów Wi-Fi i Bluetooth](polaroid/kernel/README.md#diskless-sdio-and-uart1-pin-check) odczytuje też ustawienie GPIO0_D6, które może kolidować ze sterowaniem głośnikiem. W dwóch symulacjach startu z microSD moduł ARM poprawnie rozróżnił dwa zestawy ustawień bez włączania radia i bez odczytów z układu zasilania. Na tablecie trzeba jeszcze sprawdzić ustawienia po starcie i zmierzyć napięcie SDIO.

Na działającym tablecie potwierdziliśmy AXP192 na I²C0 pod adresem `0x34` oraz piny GPIO0_A0 i GPIO0_A1. Osobny profil diagnostyczny odczytuje tryb i stan wyjść bez uruchamiania głównego sterownika zasilania. W trzech rozruchach QEMU odbiornik USB dostał po dwa zgodne raporty przed odłączeniem i po ponownym podłączeniu. Przy błędzie drugiego odczytu oba połączenia zgłosiły brak pomiaru. W każdym rozruchu sterownik wykonał tylko dwa odczyty I²C i nie zapisał żadnego rejestru. W [symulacji startu z karty SD](polaroid/kernel/README.md#diskless-sd-rehearsal-for-the-axp192-samples) osobne obrazy dla radia i aparatów załadowały moduł i poprawnie zgłosiły brak pomiaru bez emulowanego AXP192. Dla obu sprawdziliśmy zawartość obrazu i puste obszary na całej karcie wirtualnej. Pierwszy obraz SD pozostaje bez tej diagnostyki. Przed próbą na płycie trzeba potwierdzić zasilanie magistrali po zimnym starcie.

W czterech próbach QEMU sterowniki zasilania radia i baterii korzystały z tego samego sterownika AXP192 w Linuksie. Przy trybie pinów `0x00` sterownik odmówił sterowania radiem. Przy `0x85` ustawił niski poziom na linii Wi-Fi i zwolnił linię Bluetooth na symulowanej magistrali. W obu przypadkach pozostawił tryb pinów bez zmian. Nadal trzeba odczytać ten tryb po zimnym starcie tabletu, zanim włączymy sterowanie radiem.

W osobnej próbie QEMU bez kontrolera Bluetooth główny wątek usługi zużył 516,07 s czasu procesora w ciągu 612,62 s, czyli 84,2% jednego rdzenia. Po każdej pustej odpowiedzi natychmiast ponawiał zapytanie. Poprawiona usługa ARMv7 czeka na zdarzenie i ponawia zapytanie po 500 ms ciszy. W krótkim teście ARMv7 z opóźnionym wykryciem kontrolera obciążenie spadło z 91,9% do 1,4% rdzenia. Dla obu symulowanych wersji ROM układu RTL8723BS sprawdziliśmy przesłanie firmware’u VQ0, dwa resety HCI i wymianę pakietów ACL. W pełnym Androidzie 17 po wybudzeniu główny wątek Bluetooth zużył przed poprawką 513,17 s czasu procesora przez 612,49 s, a po poprawce 0,54 s przez 610,35 s. Wirtualny rdzeń był wtedy bezczynny przez 83,1% czasu. Test radia na tablecie pozostaje do wykonania.

Na tablecie sterownik SDIO zgłaszał GPIO 30 jako linię zasilania, a sterownik głośnika używał jej jako wyjścia. W nowych konfiguracjach SDIO zachowaliśmy tylko zegar, polecenia i cztery linie danych. Przy pakowaniu starszych konfiguracji usuwamy przypisanie GPIO 30 do SDIO z kopii drzewa urządzeń. Kontroler pozostaje wyłączony.

W QEMU sterownik zasilania Wi-Fi po pojedynczym błędzie I²C ponowił operację, zachowując zmianę stanu Bluetooth. Po utracie potwierdzenia zapisu sprawdził stan wyjścia i uniknął powtórnego zapisu. Sterownik sprawdza teraz również, czy po potwierdzonym zapisie zmienił się bit Wi‑Fi w rejestrze AXP192. W symulacji pojedynczą pominiętą zmianę naprawił przy drugiej próbie, a po dwóch nieudanych zapisach zwrócił błąd. Gdy układ przełączył piny na sterowanie ładowarką, sterownik przerwał próbę. W symulacji fabryczny U-Boot sprawdził siedem typów układów zasilania, pomijając AXP192. Oba obrazy diagnostyczne wystartowały w QEMU również z ustawieniami zegara procesora odpowiadającymi 600 MHz po niewykryciu układu zasilania. Do sprawdzenia na płycie pozostają napięcia i stan pinów po włączeniu tabletu.

Odtworzyliśmy inicjalizację Wi-Fi z fabrycznego jądra na symulowanym ARM. Dla RK3126 sterownik pomija wpis `sdio_vref` o wartości 1800 mV. Napięcie na płytce pozostaje nieznane. Narzędzie do budowania obrazu SD odrzuca próby przeniesienia tego ustawienia do nowego systemu.

W teście ARM sterownik Bluetooth zgłaszał udane uśpienie nawet po błędzie wyłączenia radia. Po poprawce przekazuje błąd do systemu i przywraca wcześniej włączone sterowanie przepływem UART. Dwie z 16 prób błędów dotyczą bezpośrednio okablowania Polaroida. Pozostałe sprawdzają wspólny kod sterownika. W QEMU dla wszystkich 256 początkowych wartości rejestru AXP192 sterownik wykrywał brak zmiany bitu Bluetooth mimo potwierdzenia zapisu. Po przejściowym błędzie odczytu ponawiał tylko odczyt, bez dodatkowego impulsu zasilania. Moduł H5 wybrany do pakietu rozruchowego przeszedł pięć testów ARM z symulowanymi odpowiedziami urządzeń. Po wznowieniu sterownik zleca ponowne wykrycie RTL8723BS. Powrót połączenia z fizycznym urządzeniem pozostaje do sprawdzenia.

Test KeyMint w QEMU potwierdził obsługę klucza HMAC używanego do losowania adresu MAC. Nie sprawdzono zachowania tego klucza po restarcie. W QEMU Android 17 uzyskał adres przez DHCP, odebrał ping i pobrał przez HTTP 8 bajtów z drugiej maszyny ARM. Po wcześniejszym rozłączeniu w 0,64 s dwie kolejne próby potwierdziły ponad 5 minut połączenia, także bez diagnostyki jądra. W obu Bluetooth osiągnął stan ON. Osobno aplikacja odebrała filtrowane ogłoszenie BLE, a kontroler potwierdził zatrzymanie skanowania. W symulacji ARM fabryczny i nowy sterownik Wi-Fi przesłały te same 32 076 bajtów firmware’u do modelu radia. Nowy sterownik powtórzył transfer po błędzie zapisu na trzeciej stronie i zgłosił błąd przy braku potwierdzenia gotowości układu. Na tablecie z fabrycznym systemem potwierdziliśmy identyfikator SDIO `024c:b723` obsługiwany przez nowy sterownik. W QEMU obraz z modułami radia zajmuje 10,8 z 12 MiB. Android przed zamontowaniem systemu odczytał firmware Wi-Fi i Bluetooth oraz sprawdził bazę częstotliwości. W QEMU sterownik Bluetooth H5 wysłał prawidłowe ramki SYNC i CONFIG przez symulowany port szeregowy przy 115 200 bodów. Przy 1,5 Mbaud z kontrolą przepływu sprawdziliśmy oba warianty VQ0 i reset HCI. ROM 0 otrzymał 88 fragmentów (22 071 bajtów), a ROM 1 otrzymał 96 (24 087 bajtów). W obu wariantach klient Androida 17 przez Binder zlecił kolejny reset i odebrał zwrócony pakiet ACL przez H5. Symulator nie wykonuje firmware. W dłuższej próbie z kartą SD symulator odrzucił polecenie `SET_EVENT_MASK` i proces Bluetooth wielokrotnie się zakończył. Po poprawce symulator zaakceptował polecenie. W trakcie rozsyłania `BOOT_COMPLETED` Android zgłosił stan Bluetooth `ON` i zero awarii usługi. SELinux dwukrotnie odmówił SystemUI odczytu właściwości LE Audio. Po poprawce SystemUI obie odmowy zniknęły z logu. W dwurdzeniowej próbie z wirtualną kartą Android zakończył obsługę `BOOT_COMPLETED`. Po tym zdarzeniu symulowany Bluetooth H5 nadal miał stan `ON` i zero awarii. Internet, parowanie i działanie RTL8723BS pod Androidem 17 na tablecie wymagają testów.

#### Ekran i dotyk

**Wspólny obraz SD.** W profilu `--radio-touch` obraz startowy z jądrem i sterownikami Wi-Fi, Bluetooth i Silead zajmuje 11 354 112 z 12 582 912 bajtów partycji rozruchowej. Z fabrycznych obrazów startowego i recovery uzyskaliśmy identyczne 148 stron firmware’u dotyku. Oznaczenie `0x3670` w danych nie wystarcza do ustalenia modelu układu. Firmware pozostaje poza repozytorium.

W QEMU na karcie 15,93 GB Android 17 załadował wszystkie trzy sterowniki przed rozpoznaniem partycji startowej po UUID i dotarł do drugiego etapu `init`. W drugiej próbie ten sam sterownik Silead obsłużył błąd resetu i wznowił pracę na wirtualnej magistrali I²C. Oba warianty zatrzymały start przy błędnej pojemności karty lub niezgodnym UUID partycji danych. Obraz z symulatorem kontrolera został automatycznie usunięty.

Na fabrycznym Androidzie ekran działał w rozdzielczości 1024×600 przy 55,804 Hz i gęstości logicznej 160 dpi. W QEMU sterowniki VOP i LVDS wystartowały przed drugim etapem `init`. Android zareagował na polecenie `input touchscreen swipe`, które omija kontroler. Po rozruchu w QEMU zmienił jasność dla trzech nastaw. W osobnej próbie z USB ekran nadal zgłaszał 0,75 po ustawieniu 0,5. Sterownik zmienił jasność dopiero po zakończeniu testu. W osobnym teście sterownik zwolnił oba kontakty przy usypianiu.

W QEMU na obrazach 4 GiB i 15,93 GB połączony test ekranu i dotyku dotarł do drugiego etapu `init` Androida 17. Sterownik Silead wysłał 4884 zapisy do wirtualnego kontrolera I²C. Po symulowanej utracie firmware załadował je ponownie. Po błędzie resetu zablokował przerwania i przywrócił je przy kolejnym wznowieniu. W próbie kontrolnej na 4 GiB z niezmodyfikowanym sterownikiem jądro zatrzymało się w `panic`. Ten test nie sprawdza jeszcze reakcji aplikacji na dotyk ani fizycznego panelu.

W [wariancie SD z LVDS](polaroid/README.md#rockchip-drm-on-the-private-sd-image) MiniLoader i wirtualny monitor przekazały identyczne drzewo urządzenia. Linux zarejestrował kontroler obrazu i mostek LVDS w DRM. Po zwolnieniu kontroli nad DRM przez alokator kompozytor przypisał LVDS-1 do głównego ekranu zamiast tworzyć ekran zastępczy 1024×768. Po dodaniu przerwań VOP zniknął błąd oczekiwania na synchronizację. Renderowanie w tej próbie było programowe. W osobnej próbie z wydłużonymi limitami czasu w QEMU po uruchomieniu animacji startowej sprawdziliśmy zawartość buforów WIN0. Dla każdej klatki model przeszedł przez tablice IOMMU i odczytał po 32 piksele z każdego z 600 wierszy. Dwie próbki po 19 200 pikseli były niejednolite i różniły się kolorem po pominięciu kanału alfa. Test nie sprawdza sygnału na przewodach LVDS. Próba z bibliotekami dla Mali w QEMU bez GPU ujawniła odczyt niezainicjalizowanego wskaźnika. Po poprawce EGL zwraca błąd inicjalizacji, a SurfaceFlinger nadal przerywa start bez sterownika. Z tą samą poprawką i programowym renderowaniem Android wykrył ekran LVDS. Po poprawce SELinux kompozytor odczytał skalę jasności do 255 i przypisał podświetlenie do ekranu 0. Przy wykrywaniu podświetlenie było wyłączone. Zegar PWM na tablecie ma 74,25 MHz. Po odtworzeniu tej częstotliwości w QEMU sterownik programuje okres 1856 taktów. W teście kompozytora zmiana jasności z 75% na 50% po wyłączeniu przywracała na chwilę 75%. Po poprawce kompozytor najpierw ustawia nową wartość, a następnie włącza wyjście. Dla 25%, 75%, wyłączenia i 50% QEMU zapisało kolejno 458, 1390, 0 i 924 takty aktywne. To test wywołań kompozytora. Przy próbie sterowania przez Androida w tym profilu QEMU proces systemowy utknął na optymalizacji aplikacji i po 63 s zatrzymał go Watchdog. W kolejnej próbie Android wykorzystał przygotowane wcześniej pliki dla 21 aplikacji z modułów APEX. Pominął kompilację wszystkich 97 pakietów, ale Watchdog ponownie zatrzymał proces po 63 s blokady głównego wątku. Przyczyny drugiej blokady jeszcze nie potwierdziliśmy. W dwóch kolejnych próbach proces Zygote przerwał ładowanie klas sygnałem SIGABRT, zarówno przy zwykłej animacji, jak i przy uproszczonej.

W próbie z wydłużonymi limitami czasu Android zgłosił gotowość menedżera aktywności. Podczas startu system odczytał zadane wartości 25%, 75% i 50%, ale usługa zasilania nadal wymuszała jasność startową. Wypełnienie PWM pozostało na poziomie 735 z 1856 taktów. W zasobach Polaroida zmieniliśmy domyślną jasność Androida ze 102 na 129. Po przeliczeniu przez kompozytor daje to poziom 128/255, taki jak przy starcie jądra. W QEMU do chwili zgłoszenia gotowości menedżera aktywności PWM utrzymał 931 z 1856 taktów. W dwóch próbach po sygnale gotowości usługi zasilania Android dla 25%, 75% i 50% ustawił kolejno 465, 1390 i 924 takty. Pomiar zakończył się przed potwierdzeniem pełnego rozruchu użytkownika. Pierwszą nastawę system zaokrąglił do 25,20%. Przesyłanie pikseli i regulacja jasności na tablecie pod Androidem 17 pozostają niesprawdzone. Próba gestów poniżej korzystała z osobnego ekranu wirtualnego.

W teście ARM sterownik LVDS przekazał do DRM nominalne wymiary 163 × 95 mm wyliczone z DPI fabrycznego systemu. W symulacji kod ARM ustawił format LVDS 2 i dithering RGB666. Nadajnik ustawia bit MSB przed zwolnieniem resetu. Sterownik pobiera teraz brakujący zegar hosta MIPI. W 11 próbach błędów zasilania, zegarów i resetu zatrzymał się przed dostępem do rejestrów PHY.

W teście ARM przy zdjęciu dwóch palców w czasie uśpienia sterownika oba kontakty pozostawały aktywne. Po poprawce w trzech kolejnych próbach lista kontaktów była pusta po wznowieniu. Ponowne dotknięcia w tych samych miejscach dostawały nowe identyfikatory. Test obejmował sterownik i klienta Bionic Androida 17 w QEMU. Pozostaje sprawdzić pełne usypianie tabletu.

W próbie z wymuszonym błędem I²C sterownik wyłączył przerwanie i przywrócił je przy kolejnym wznowieniu. Po starcie Androida 17 i wybudzeniu ekranu aplikacja odebrała cały gest. Usługi audio działały bez restartu do chwili sprawdzenia pulpitu. W tym samym rozruchu jądro zgłosiło przestój RCU po 976,5 s. Test stabilności nie przeszedł.

W QEMU zweryfikowano wszystkie 614 400 pikseli. W teście sterownika symulowany gest dał kolejno 1, 2, 2, 1 i 0 aktywnych kontaktów. Android 17 przypisał wirtualny kontroler do ekranu 1024×600 w trybie bezpośrednim. Po zakończeniu rozruchu aplikacja odebrała wszystkie 8 zdarzeń gestu. Zgadzały się współrzędne, kolejność i identyfikatory palców po uniesieniu jednego z nich. Fabryczny Android przelicza osie 0–800 i 0–480 na 0–1023 i 0–599. W obu fabrycznych obrazach tabela dotyku zawiera znacznik `0x3670`. Symulator GSL3670 sprawdził kolejność stron i wartości osi podczas 4884 zapisów I²C. W QEMU na ARM sterownik wznowił pracę zarówno po zachowaniu firmware, jak i po jego utracie i ponownym załadowaniu. Po obu próbach Linux odebrał gest przez evdev. W kolejnym rozruchu Androida 17 po obu cyklach sterownika aplikacja odebrała 8 z 8 zdarzeń. Test obejmował procedury sterownika bez usypiania całego systemu. W profilu GSL3670 aplikacja początkowo odrzuciła dotyk oznaczony jako zasłonięty. W kolejnej próbie na dwóch rdzeniach z OP-TEE po dwóch odczytach stanu okna aplikacja odebrała wszystkie 8 zdarzeń. Przyczyny wcześniejszego zasłonięcia nie ustalono. Oznaczenie fizycznego układu pozostaje niepotwierdzone. Sterownik z obu obrazów fabrycznych używa przerwania GPIO0_A2 aktywnego stanem wysokim. W nowym jądrze [obsługa dotyku](polaroid/kernel/README.md#silead-touch-input) pozostaje wyłączona do ustalenia wariantu kontrolera i zasilania. Fabryczny Android zgłaszał zegar panelu 39,6 MHz przy źródle 594 MHz. Kod ARM obu wariantów jądra z OP-TEE odtworzył dzielnik 15 w symulacji rejestru dla 256 stanów początkowych. Panel i dotyk wymagają próby na tablecie z Androidem 17.

**Wybudzanie dotyku.** Fabryczny sterownik zapisuje cztery zera do rejestru `0xbc`, a Linux 7.3.9 zapisuje jedno. W QEMU po dodaniu opcjonalnego zapisu czterech bajtów sterownik wznowił obsługę gestów również po wymuszonym błędzie I²C i ponownym wybudzeniu. Na fizycznej płycie ten wariant pozostaje wyłączony.

**Kalibracja dotyku pozostaje otwarta.** Test gestów w Androidzie używał współrzędnych już przeliczonych do zakresu 800×480. W osobnej symulacji fabryczny sterownik ARM zamienił próbkę I²C (832, 448) na środek (400, 240). Obie osie zmieniały się w przeciwnym kierunku niż wartości wejściowe. W QEMU sterownik Silead z odwróconymi osiami 0–1664 i 0–896 przekazał klientowi Bionic prawidłowe pozycje obu kontaktów przed każdym z trzech uśpień sterownika i po wznowieniu. W osobnej próbie pięć kontaktów w 24 bajtach odpowiadało czterem narożnikom i środkowi ekranu. Po poprawce sterownik ogranicza współrzędne przed odwróceniem osi i pomija niepełne rekordy. Wcześniej przy przekroczeniu zakresu o jeden odczytaliśmy X = −1. Zakresy są robocze. Trzeba jeszcze sprawdzić dane z fizycznego kontrolera i położenie dotyku na ekranie.

#### Wideo

**Programowe H.264 w Androidzie 17.** W QEMU na ARMv7 [dekoder AOSP libavc](polaroid/android/README.md#armv7-software-decode-into-nv12-across-32-pictures) zdekodował 32 klatki 640×480 do jednego bufora graficznego Androida. Po każdej klatce sprawdziliśmy znacznik czasu oraz wszystkie 460 800 bajtów obrazu. Celowa zmiana jednej próbki jasności w ostatniej klatce została wykryta. W kolejnym rozruchu aplikacja [przez MediaCodec](polaroid/android/README.md#mediacodec-image-output-for-32-pictures) odebrała 32/32 klatki z dekodera programowego. Sprawdziła wszystkie 14 745 600 próbek YUV, odstępy 40 ms między znacznikami czasu i koniec strumienia. Ten test nie wyświetlał klatek i nie mierzy płynności odtwarzania na tablecie.

**Android 17, test ARMv7 w QEMU.** Wirtualny sterownik VISL obsłużył dwie klatki H.264 640×480 w jednym buforze DMA-BUF. Zwrócił oba znaczniki czasu, a bufor pozostał czytelny po zamknięciu dekodera. FFmpeg niezależnie zdekodował obie klatki wzorcowe. [Próba dla Hantro](polaroid/android/README.md#two-consecutive-h264-requests) wykrywa pozostawienie starych pikseli. W [kolejnej próbie](polaroid/android/README.md#h264-reference-picture) sterownik przyjął klatkę P ze wskazaniem poprzedniej klatki i zapisał wynik w osobnym buforze. W [serii 32 klatek](polaroid/android/README.md#h264-capture-rotation) kod jądra ARM poprawnie wybrał poprzedni bufor we wszystkich 31 odwołaniach. FFmpeg niezależnie zdekodował całą serię. Dekodowanie sprzętowe na Androidzie 17 wymaga jeszcze próby na tablecie.

**Tablet, Android 5.1.1** — sprzętowy dekoder Rockchipa przetworzył 4/4 klatki H.264 320×192. Dla klatki 640×480 zgodne były wszystkie 460 800 bajtów jasności i koloru, czas prezentacji i koniec strumienia. W kolejnej próbie Mali-400 przeliczył kolory i przeskalował zdekodowaną klatkę do 800×600 z pasami po bokach. Wszystkie 614 400 pikseli bufora 1024×600 przeszły kontrolę poza ekranem. Programowy libavc z Androida 17 osiągnął w RAM 45–46 kl./s dla 720p na trzech rdzeniach, po skalowaniu do 1024×600 około 21 kl./s dla 720p i 42 kl./s dla 360p. To krótkie próbki bez wyświetlania, sieci i dźwięku. **Android 17 w QEMU** — MediaCodec i SurfaceView przeszły test 4/4 klatek. Klient [testowego sterownika Hantro](polaroid/kernel/README.md#rk3126-decoder-lab-profile) używa tej samej klatki 640×480 co tablet. Odrzuca wzorzec z wirtualnego dekodera. W zwykłym obrazie VPU jest wyłączony. Sprzętowe dekodowanie i płynność wyświetlania pod Androidem 17 na tablecie pozostają niesprawdzone.

#### Aparaty

Fabryczny system wykrywa przedni aparat. Odczyt identyfikatora tylnego nie powiódł się. W symulacji wybór zegara aparatu zmieniał też zegar portu Bluetooth. Po poprawce ustawienia pozostały niezależne we wszystkich 256 kombinacjach. Oba aparaty są wyłączone w nowym jądrze do weryfikacji zasilania i sygnałów.

W QEMU na ARM sterownik odrzucił niepełną klatkę i wznowił przekazywanie buforów po wyczerpaniu kolejki. Wspólny bufor awaryjny ma 600 KiB. NV12M wykorzystuje 450 KiB, a NV16M całe 600 KiB. Program ARM32 z biblioteką Bionic Androida 17 odebrał przez V4L2 cztery klatki testowe. Drugi proces odczytał je przez DMA-BUF. Każdy porównał ze wzorcem 2 150 400 bajtów. Wzorzec wygenerowało jądro w emulatorze.

Program przekonwertował też obydwa formaty na bufory graficzne Androida `YCbCr_420_888`. Po ponownym imporcie sprawdził zawartość obu płaszczyzn obrazu. W dwóch próbach ARM w QEMU program zakodował po cztery klatki testowe 640×480 do JPEG i odczytał je biblioteką Androida 17. Sprawdził rozmiar, próbkowanie kolorów i błąd każdego kanału. Po poprawce testowego sterownika grafiki w QEMU pojedynczy bufor JPEG zajmuje 512 KiB zamiast 32 MiB. W dwóch próbach Android odczytał wszystkie osiem zdjęć po zwolnieniu pierwotnego uchwytu. W [teście metadanych Androida](polaroid/kernel/README.md#native-android-camera-metadata) ustawienie jakości JPEG w żądaniu steruje enkoderem. Wynik zawiera rozmiar zdjęcia i czas odbioru klatki. W [sześciu próbach ARM](polaroid/android/README.md#camera-nv12-on-the-vkms-render-node) drugi proces odczytał wszystkie piksele testowych klatek NV12 przez Mapper5 po zwolnieniu uchwytów przez producenta. W [dziewięciu próbach z wirtualnym kontrolerem Rockchip](polaroid/android/README.md#diskless-rockchip-export-to-a-vkms-render-client) sprawdziliśmy też przekazywanie klatek do oddzielnego urządzenia VKMS. Podgląd w osobnej próbie ARM przeszedł przez bufory Androida i trafił na wirtualny ekran. W pełnym systemie starszy sterownik grafiki nie przydzielił buforów. Po dodaniu NV12 [aplikacja Camera2](polaroid/android/camera2probe/) sprawdziła wszystkie 921 600 bajtów dwóch klatek i dopasowała czasy obrazów do wyników przechwytywania. To krótka seria. W osobnym [teście przez Binder](polaroid/kernel/README.md#camera-provider-discovery-over-binder) klient ARM odebrał i zdekodował w tym samym buforze dwa zdjęcia JPEG 640×480. Tablice kwantyzacji odpowiadały ustawieniom jakości 90 i 70. W kolejnej próbie na ARM jeden odczyt z wirtualnego czujnika dał jednocześnie podgląd NV12 i zdjęcie JPEG. Klient Binder ponownie zakodował podgląd i potwierdził zgodność obu zdjęć bajt po bajcie. W pełnym Androidzie 17 aplikacja Camera2 odebrała JPEG o rozmiarze 35 905 bajtów przy jakości 90. Dekoder potwierdził wymiary 640×480, a czas obrazu zgadzał się z wynikiem przechwytywania. Źródłem był wzór z wirtualnego czujnika. W [teście ciągłego podglądu](polaroid/android/camera2probe/#repeating-preview) aplikacja odebrała 34 klatki z obu buforów i dopasowała je do 34 wyników Camera2. Po zatrzymaniu sekwencji odebrała ostatni obraz i zamknęła sesję. Próba nie mierzy płynności wyświetlania. Obie fizyczne matryce pozostają do sprawdzenia.

**Sterownik i aplikacja.** W QEMU na ARM [sterownik GC0329 połączył się z odbiornikiem RK3126](polaroid/kernel/README.md#rk3126-pixel-input-and-parallel-capture) przez V4L2. Kolejka Linuksa obsłużyła bufory 640×480 w formatach NV12M i NV16M, również po błędzie czujnika. Rejestry i przerwania były symulowane. [Test podglądu](polaroid/gallery/camera-preview.png) potwierdził cztery kolejne klatki na ekranie VKMS. W osobnej [próbie przez Binder](polaroid/kernel/README.md#camera-provider-discovery-over-binder) proces klienta wykrył symulowany przedni aparat i odczytał szablony podglądu oraz zdjęcia. Klient odebrał 12 klatek 640×480, anulował dwa żądania i odebrał kolejne dwie klatki w tych samych buforach. Test potwierdził synchronizację dostępu do buforów, obsługę błędu producenta i zamknięcie sesji w trakcie oczekiwania na obraz. W [teście systemowej usługi aparatu](polaroid/kernel/README.md#camera-provider-in-the-platform-registry) Android 17 wykrył wirtualny przedni aparat. Przed restartem i po nim klient odebrał po dwie syntetyczne klatki 640×480 przez Binder przy włączonym SELinux. Test wykrył nawet celową zmianę jednego bajtu drugiej klatki.

W pełnym Androidzie 17 na ARM w QEMU [aplikacja Camera2](polaroid/gallery/camera2.png) odebrała i sprawdziła dwie klatki 640×480 z wirtualnego przedniego aparatu. W osobnym uruchomieniu [test zdjęcia](polaroid/android/camera2probe/#single-jpeg-test) potwierdził odbiór, dekodowanie i wyświetlenie JPEG w aplikacji. CameraService zamknął sesję bez błędu konfiguracji. W [teście jednej ekspozycji](polaroid/android/camera2probe/#paired-yuv-and-jpeg) aplikacja odebrała jednocześnie obraz YUV i JPEG 640×480 z identycznym znacznikiem czasu. W trybie ciągłym aplikacja sprawdziła 34 klatki YUV i zatrzymała podgląd.

**Zasilanie.** W QEMU [sterownik AXP192](polaroid/kernel/README.md#camera-powerdown-lines) zablokował jednoczesne włączenie obu symulowanych aparatów. Na symulowanej magistrali I²C zmiana linii każdego aparatu zachowała stan linii radia. Po błędzie wyłączenia GC0329 sterownik wznowił pracę dopiero po przywróceniu kontroli nad linią zasilania. Przygotowaliśmy też [odczyt trybu linii aparatów](polaroid/kernel/README.md#isolated-axp192-measurement) bez zapisu do AXP192.

**Ponowne otwieranie aparatu.** W [próbie pięciu sesji](polaroid/android/camera2probe/#five-sessions-per-boot) pięć procesów aplikacji po kolei otworzyło i zamknęło ten sam wirtualny aparat bez restartu CameraService. Każdy najpierw sprawdził obsługę swojej konfiguracji. W czwartej sesji obraz YUV i zdjęcie JPEG o rozmiarze 35 905 bajtów miały ten sam znacznik czasu.

Wcześniej kolejka ośmiu kopii obrazu zapełniała się podczas sprawdzania klatek. Dla dwóch powtarzalnych wzorów testowych aplikacja przechowuje teraz po jednej kopii i porównuje z nią każdy kolejny obraz z tego samego bufora. Po zakończeniu sesji nie publikuje już zaległych wyników. Ta optymalizacja dotyczy syntetycznego źródła obrazu. W osobnym teście ARM ośmiokrotnie otworzyliśmy aparat po utracie uchwytu sesji bez wywołania `close()`.

#### USB i microSD

W jednej próbie Androida 17 w QEMU [przechwytywanie obrazu do animacji przejścia](polaroid/android/fuse-start/README.md#transition-capture-during-user-unlock) trwało jeszcze po 20 s od rozpoczęcia aktualizacji konfiguracji ekranu. W tym czasie Android rozpoczął montowanie pamięci. Pierwsza próba montowania przekroczyła limit czasu, a przy drugiej FUSE wystartował 63,347 s od pierwszego żądania. W [próbie z synchronizacją okien BLAST](polaroid/android/fuse-start/README.md#first-blast-comparison-on-quad-armv7) aktualizacja konfiguracji skróciła się z 23,438 do 1,220 s. Montowanie dwukrotnie przekroczyło limit czasu, a FUSE wystartował po 65,905 s. Po odzyskaniu dostępu do plików w obu próbach Android otworzył selektor zdjęć, przekazał aplikacji prawo do odczytu obrazu i usunął plik testowy. BLAST pozostaje opcją testową.

**Start ADB.** W Androidzie 17 bez wirtualnego kontrolera USB konfiguracja ADB powtarzała się 50 razy w pierwszej minucie od otwarcia FunctionFS. Po poprawce w tym samym czasie wystąpiła jedna próba. Z wirtualnym kontrolerem host rozpoznał urządzenie w trybie High Speed po jednej konfiguracji. Autoryzacja komputera i przesyłanie plików na tablecie pozostają do sprawdzenia.

**Ponowienie po błędzie bazy karty.** Przy włączonej obsłudze stałych adresów plików Android mógł zapamiętać, że baza odzyskiwania karty jest gotowa, mimo błędu otwarcia. [Poprawka MediaProvider](polaroid/android/leveldb/README.md#public-volume-open-failures) przekazuje błąd do Javy. Na komputerze po zwolnieniu blokady LevelDB druga próba otwarcia powiodła się, a po zamknięciu i ponownym otwarciu obu baz odczytaliśmy z nich różne zapisane wartości. Biblioteka ARMv7 wymaga jeszcze próby w Androidzie.

**Wirtualna karta w Androidzie 17.** [Test zapisu i ponownego montowania](polaroid/README.md#public-volume-on-a-disposable-android-17-guest) przeszedł na komputerze z symulowaną usługą pamięci. Wykrył zmianę nośnika i uszkodzenie pliku. Wynik pełnej próby w Androidzie pozostaje otwarty. Przy odtwarzaniu logów trzech prób z błędami zapisu po stronie komputera kontrola QEMU odrzuciła wszystkie trzy.

**Karta jako pamięć wymienna.** Opcja <code>--public-sd</code> w [teście tabletu](polaroid/README.md#physical-acceptance) sprawdza, czy Android zamontował kartę ze slotu RK3126 i udostępnił ją do zapisu użytkownikowi 0. Nie zapisuje plików. Ma zastosowanie przy starcie z innego nośnika. W obecnym układzie rozruchowym karta zawiera partycje systemu. Filtr przeszedł testy na komputerze.

**Kontrola karty przed rozruchem.** [Narzędzie do porównania odczytu](polaroid/kernel/README.md#read-only-comparison-after-reinserting-a-microsd) sprawdza każdy sektor po ponownym włożeniu karty do czytnika. W próbie na plikach obie kopie obrazów diagnostycznych (USB oraz USB z ekranem) zgadzały się we wszystkich 31 116 288 sektorach. Po zmianie ostatniego bajtu każdej kopii narzędzie wskazało sektor 31 116 287. W symulacji narzędzie odrzuciło zmianę nośnika po otwarciu czytnika i podczas porównania, mimo zgodnego rozmiaru i numeru urządzenia. Test z fizyczną kartą pozostaje do wykonania.

**Zasilanie microSD.** W symulacji sterownik fabrycznego Androida ustawił bit zasilania kontrolera przed przejściem na 400 kHz i wyzerował go przy wyłączeniu. W czterech próbach QEMU jądro portu również ustawiło ten bit przed pierwszą komendą karty. Po dodaniu obsługi pinów w QEMU Linux przełączył linie UART2 na dane microSD i rozpoczął odczyt czterobitowy. Prawidłowy obraz dotarł do drugiego etapu `init`. Emulator odrzucił komendy przy wyłączonym zegarze lub zasilaniu kontrolera. Na tablecie bez wykrytej karty linia GPIO1_B6 była nieprzypisana. Nadal nie znamy napięcia w gnieździe po włożeniu karty.

Na komputerze sprawdziliśmy odbiór komunikatu o starcie PID 1 i Bindera. Odbiornik wyłącza echo portu szeregowego i wymaga pełnej linii zgodnej z programem w obrazie ARM. Testy obejmują podział wiadomości między odczyty, uszkodzony komunikat, błąd odczytu i ponowne połączenie. Na tablecie trzeba jeszcze potwierdzić ten komunikat i osobno sprawdzić powrót fabrycznego Androida.

**Pamięć przed startem jądra.** Po podaniu symulowanego wyniku pomiaru 1 GiB kod DDR 2.03 utworzył wpis dla jednego ciągłego obszaru RAM. U-Boot przekazał go do drzewa urządzeń bez wydzielania pamięci dla OP-TEE. W QEMU odczytaliśmy też tablicę rezerwacji fabrycznego jądra recovery przed inicjalizacją stronicowania. Żaden z sześciu obszarów nie obejmował adresu `0x68400000`. Wcześniejszy test z przerwą 16 MiB wymagał podania dwóch obszarów. W nowym wariancie `--single-bank` drzewo urządzeń wyłącza z normalnego mapowania jądra 16 MiB od adresu `0x68400000`. Rezerwacja przetrwała poprawki U-Boota. Odczytaliśmy ją w QEMU po przetworzeniu parametrów startowych i przed inicjalizacją przerwań. Rozmiar i adres dotyczą testowego OP-TEE. Nie potwierdzają działania bezpiecznego monitora na tablecie. Osobno sprawdziliśmy, że przy znaczniku MaskROM zapisanym przez U-Boota kod DDR wraca przed konfiguracją zegarów. Nie wiemy, jak zareaguje fizyczny BootROM.

**Wczesny rozruch z microSD.** Do prywatnego obrazu 4 GiB dodaliśmy blok startowy o długości 136 sektorów od LBA 64. Powstał z publicznych składników. Pierwszy sektor oraz sekcje DDR i MiniLoader zgadzają się z pięcioma kopiami na eMMC. Nowy blok wskazuje normalny start z karty. Skopiowanie bloku z eMMC wskazałoby aktualizację. W symulacji kod MiniLoadera odczytał U-Boota z gotowego pliku zarówno po sukcesie, jak i błędzie inicjalizacji eMMC. Jądro dotarło do etapu przed inicjalizacją przerwań. W osobnej próbie emulowany Cortex-A7 wykonał kod startowy MiniLoadera. Kod skopiował tablicę wektorów oraz 61 628 bajtów programu i danych, po czym przeszedł do trybu Thumb. W tej samej pamięci MiniLoader przekazał sterowanie do U-Boota. Emulator wykonał 47 instrukcji U-Boota do pierwszego wywołania konfiguracji płyty. Symulacja korzysta z wirtualnego zegara i niezaprogramowanych rejestrów eFuse. Nie znamy stanu zabezpieczeń fizycznego układu. Wybór nośnika przez BootROM, inicjalizacja RAM i start na sprzęcie pozostają niesprawdzone. **Nie wgrywaj tego obrazu na tablet ani kartę.**

**Wybór karty przed U-Bootem.** W emulacji MiniLoader 2.25 rozpoznał znacznik na obrazie karty zarówno przy udanym odczycie eMMC, jak i po błędzie odczytu sektora 64 eMMC. W pierwszym wariancie bez U-Boota kod sprawdził osiem miejsc na obrazie karty. Wszystkie były puste. W dodatkowym teście udostępniliśmy cztery fabryczne kopie U-Boota tylko w pamięci emulatora. MiniLoader odczytał poprawnie nawet ostatnią kopię, gdy trzy pierwsze zwracały błędy. Test zakończyliśmy przed weryfikacją i uruchomieniem odczytanego kodu. Po zasymulowaniu powrotu z próby startu z SD kod ponowił próbę z eMMC, nawet gdy jej inicjalizacja się nie udała. Obraz wciąż zależy więc od wcześniejszych etapów startu. Nie sprawdziliśmy na sprzęcie, czy BootROM uruchomi MiniLoader.

**Wariant QEMU z usługami Androida 17.** W próbie na jednym wirtualnym rdzeniu z wirtualnym sprzętem i testowym KeyMint umieściliśmy U-Boota i system na jednym tymczasowym obrazie SD. Po odczycie przez emulowany MiniLoader uruchomiliśmy U-Boota w QEMU. Jedna instancja OP-TEE obsłużyła cały test. Android uruchomił m.in. Zygote i SurfaceFlingera. Sprawdziliśmy też siedem programów GenericInstrumentation i cztery odmowy montowania przy nieprawidłowej konfiguracji. Ta próba zakończyła się przed startem pulpitu.

**Obraz z U-Bootem.** W wariancie `--selector-record --store-uboot` cztery kopie fabrycznego U-Boota zajmują 4 MiB. Po symulacji odczytu pierwszej kopii przekazaliśmy jej kod do osobnego testu startu z wirtualnym OP-TEE. U-Boot wczytał z tego samego obrazu 17 146 sektorów jądra, 3104 sektory ramdysku oraz 29 681 bajtów drzewa urządzeń. Jądro dotarło do punktu przed inicjalizacją przerwań. MiniLoader działał w emulatorze, a sprawdzenie i przekazanie sterowania przez fizyczny bootloader pozostają niepotwierdzone.

**Prywatny obraz diagnostyczny dla płyty.** Po integracji poprawek ARM32 dla BPF i przycisków ADC ponownie zbudowaliśmy obraz 4 GiB. Porównanie kodu obsługi przycisków z fabrycznym jądrem dało zgodne wyniki dla 1024 wartości wejściowych. W drzewie urządzeń z obrazu nie ma testowego okna Crypto v1, a ramdysk nie zawiera modułów wirtualnego generatora. Obraz przeszedł próbę do drugiego etapu `init` w QEMU. Nie jest gotowy do instalacji na tablecie.

**Karta w modelu kontrolera RK3126.** Z opcją `--dw-card` U-Boot i Linux korzystają z tego samego obrazu. Android wykonał osiem początkowych operacji montowania, a następnie zamontował `/metadata` do zapisu i `/system` tylko do odczytu. Wykonał `selinux_setup` i `second_stage`. Zapisy trafiły do tymczasowej warstwy QEMU. Porównanie sum kontrolnych całego obrazu potwierdziło, że plik pozostał bez zmian.

**Test porównawczy z wirtualnym OP-TEE.** W wariancie `--dw-monitor-qemu` Android korzystał z tego samego modelu kontrolera SD, testowego KeyMint i losowości z QEMU. Polecenie `vdc keymaster earlyBootEnded` zakończyło się powodzeniem. Zygote wystartował po 63 s, a SurfaceFlinger po 67 s czasu gościa. Na tym zakończyliśmy test. W kolejnym teście (`--dw-withhold-rng`) zostawiliśmy ten sam sterownik i testowy KeyMint, ale odłączyliśmy wirtualny generator. Po 24 s `prng_seeder` zgłosił błąd inicjalizacji. Mimo tego po 27 s polecenie `earlyBootEnded` zakończyło się powodzeniem, a po 81 s wystartował SurfaceFlinger. Sam start grafiki nie potwierdza więc prawidłowej pracy generatora.

**Rozruch z modelem Crypto v1 bez virtio-rng.** W wariancie `--dw-crypto-v1` po 17,6 s jądro zarejestrowało trzy odczyty po 64 bajty wykonane przez `prng_seeder`. Jądro bez poprawek ARM32 dla BPF powodowało restart podczas ładowania `offload.o`. Po ich zastosowaniu Android załadował pięć obiektów BPF dla sieci, przeszedł test `netd1shot` i uruchomił `netd`. Zygote wystartował po 68,6 s, a SurfaceFlinger po 74,2 s. To nadal test w QEMU z wirtualnym OP-TEE. Nie potwierdza połączenia Wi-Fi.

**Test usług z kartą bez wirtualnego OP-TEE.** W obrazie bez KeyMint Android zamontował `/data`, po czym dwa procesy `keystore2` dostały SIGABRT. W osobnej próbie użyliśmy obrazu testowego z programowymi usługami AOSP, Jitterentropy i emulowanym DMA. Działały `keystore2`, Gatekeeper i KeyMint, a polecenie `vdc keymaster earlyBootEnded` zakończyło się kodem 0. W jednej z kolejnych prób SurfaceFlinger zlecił uruchomienie animacji startowej, po czym zakończył się sygnałem `SIGABRT`. Nadal brakuje potwierdzenia, że w tym wariancie widać pulpit. Fizycznego gniazda SD nie sprawdziliśmy. Obraz nie zapewnia sprzętowej ochrony kluczy i nie jest przeznaczony do instalacji.

Narzędzie `polaroid/board_sd.py` zbudowało poza repozytorium obraz z systemem Android 17 (API 37), partycjami danych i metadanych oraz zabezpieczeniem przed montowaniem niewłaściwej karty. Sprawdziliśmy wszystkie 2 GiB partycji systemowej. Podczas symulacji rozruchu U-Boot wczytał drzewo urządzeń z obrazu. Jądro dostało konfigurację płyty bez zmian pod wirtualny kontroler SD. Domyślny test kończy się przed obsługą przerwań. W dodatkowej próbie z `--alias-qemu` udostępniliśmy wirtualny kontroler pod adresami RK3126. Po 240 000 cykli zegara ARM o częstotliwości 24 MHz jądro obsłużyło przerwanie i zwiększyło licznik czasu o jeden. Potem Linux uruchomił z ramdysku program `/init`. U-Boot ma dostęp do obrazu karty. Z opcją `--empty-slot` Linux widzi kontroler jako `mmc0` i skanuje puste gniazdo. Na fabrycznym Androidzie ten sam adres kontrolera odpowiada `mmc1`. Po 10 sekundach oczekiwania na kartę program odmontował `sysfs` i wstrzymał się bez uruchamiania `/init.android`, restartu i montowania partycji. **Obraz nie służy do wgrywania.** Wariant domyślny wymaga znacznika podanego przez symulator. Wariant `--selector-record` zawiera rekord wyboru SD. W tym drugim wariancie fabryczny kod sprawdził również stan restartu, przyciski i trzy sektory polecenia `misc` od LBA 24608. Bez dodatkowych argumentów i przy domyślnych ustawieniach pamięci polecenie `bootrk` wybrało partycję `boot`. Jądro dotarło do tego samego etapu z trzema rezerwacjami pamięci utworzonymi przez U-Boot. Próby z żądaniem recovery i poleceniami serwisowymi zatrzymaliśmy przed ich wykonaniem. Z opcjami `--store-uboot` i `--single-bank` dodatkowa próba zaczyna się od MiniLoadera w RAM. Emulator zachowuje stan procesora przy przejściu do U-Boota, ustawianiu zegarów i przenoszeniu kodu. Kontrolery i część funkcji płyty są symulowane. Nie potwierdziliśmy startu od włączenia zasilania.

W oddzielnej próbie z wirtualnym kontrolerem SD, OP-TEE i testową usługą KeyMint użyliśmy rekordu wyboru karty zapisanego w obrazie. Fabryczne polecenie `bootrk` samo wybrało partycję `boot`. W tym samym przebiegu QEMU Android 17 uruchomił Zygote i SurfaceFlingera. Po pierwszej poprawce UprobeStats liczba błędów ładowania spadła z czterech do trzech. Test zakończyliśmy przed startem pulpitu.

**Diagnostyka Androida 17 na ARM32.** Po poprawieniu układu rejestrów i odczytu argumentów w ArtTest, ProcessManagement i DisruptiveApp Android załadował wszystkie siedem plików UprobeStats. Testy przykładowych wywołań sprawdziły m.in. argumenty 64-bitowe na stosie. Użyte jądro ma wyłączone zdarzenia Uprobe i nie obsługuje śledzenia kodu Thumb generowanego przez ART. Osobny moduł `fuseMedia` nadal nie działa. Zwykłe FUSE jest dostępne.

Na tablecie fabryczny system zgłosił typ `MMC` dla `mmcblk0`. Sprawdzony na komputerze kod kontroli rozruchu odrzucił ten odczyt. W QEMU na jednym rdzeniu PID 1 zatrzymał się przed montowaniem partycji przy fabrycznych parametrach eMMC, błędnym UUID w konfiguracji lub na karcie, a także po skróceniu partycji danych o 512 bajtów. Nowy test sprawdza sektory początkowe i rozmiary czterech partycji. Zgodna karta pozwoliła uruchomić Android init. W emulatorze fabryczny U-Boot odczytał z wirtualnej karty parametry obu systemów i poprawnie rozpoznał 13 partycji. Bez karty oraz po poprawnym odczycie testowej karty GPT z pustymi sektorami 64–67 wybrał emulowaną eMMC. **Nie kopiuj początku eMMC na microSD.** Gdy wirtualna karta zwróciła fabryczne sektory 64–67, U-Boot wybrał tryb aktualizacji. W siedmiu symulacjach awarii inicjalizacji eMMC bez działającej karty i z nierozpoznanym opisem trzeciego nośnika funkcja startowa płyty zwróciła zero, chociaż U-Boot nie wybrał żadnego nośnika. Test zakończył się przed jej wykonaniem. Nagłówki partycji `boot` i `recovery` z kopii zgadzają się z odczytami RockUSB. Powrót do fabrycznego systemu po wyjęciu karty pozostaje niesprawdzony. Na tablecie nie wykryto karty microSD. W osobnym teście FunctionFS w QEMU przeszły transfery dla konfiguracji ADB, MTP i PTP. W Androidzie 17 po zmianie kolejności startu jedna próba podłączenia wystarczyła do wykrycia urządzenia High Speed przez wirtualny host. Zniknęło sześć błędów zajętości kontrolera. W próbie z wirtualną kartą i OP-TEE po dodaniu kontrolera USB host wykrył urządzenie High Speed po jednym odczycie deskryptorów FunctionFS. SELinux zablokował odczyt stanu kontrolera przez konsolę. W kolejnej próbie Android nie uruchomił usługi USB. Wirtualnemu kontrolerowi brakowało etykiety SELinux. Po dodaniu etykiety do kopii testowej Android potwierdził zastosowanie funkcji USB, połączenie i konfigurację. ADB uruchomiło się raz z włączonym uwierzytelnianiem. Test nie obejmował wymiany kluczy z komputerem. W tym samym rozruchu Android potwierdził połączenie przy zablokowanym i odblokowanym ekranie. W obu nowych obrazach dla tabletu sprawdzono dwa miejsca uruchamiania obsługi USB w skompilowanym kodzie. Nowa konfiguracja wymaga zgody na dostęp komputera przez ADB. Kontrola odrzuciła oba starsze obrazy bez tego ustawienia. Okno autoryzacji i przesyłanie plików z komputera pozostają niesprawdzone. Kontrola obrazu microSD odrzuciła dziewięć błędnych konfiguracji, w tym przekierowanie kontrolera na adres eMMC. Po symulowanym błędzie odczytu karty fabryczny U-Boot wybrał eMMC, mimo że wypisał komunikat o starcie lub aktualizacji z karty. Dla 0–4 przesłanych sektorów i przy braku karty nagłówki obu partycji zgadzały się z kopią RockUSB, a w argumentach jądra było `storagemedia=emmc`. Przy udanym odczycie wirtualnej karty jądro dostało `storagemedia=sd` i cały zestaw argumentów z drzewa sprzętu. Android 17 doszedł do startu Zygote i SurfaceFlingera. Na tablecie dwa odczyty potwierdziły aktywne zegary kontrolera microSD. System widział tylko wewnętrzną pamięć MMC. Bez wykrytej karty fabryczny sterownik w trybie `udbg` przypisał dwie linie danych do UART2. Po symulacji przekazania konfiguracji przez fabryczny U-Boot wszystkie siedem pinów microSD zachowało właściwe funkcje. Test odrzucił konflikt linii danych z UART2. Na tablecie potwierdziliśmy przerwanie GPIO dla karty. Po odtworzeniu kodu fabrycznego sterownika zmieniliśmy wykrywanie karty na GPIO2_A3 aktywne stanem niskim. Oba jądra w symulacji rozpoznały oba stany. Włożenia karty i zasilania gniazda jeszcze nie sprawdziliśmy. Wybór karty przez U-Boot nie potwierdza, że tablet potrafi wystartować z niej bez sprawnej eMMC.

#### Bateria i zasilanie

**Zmiana zasilania podczas pracy.** W jednym rozruchu Androida 17 w QEMU symulator AXP192 odłączył zasilacz i USB, a następnie przywrócił oba źródła. Usługa Health zgłosiła kolejno ładowanie, rozładowanie i ponowne ładowanie. Wszystkie trzy raporty pochodziły z jednego rozruchu bez restartu usługi. Zmienialiśmy wyłącznie symulowane rejestry układu. Skoki poziomu baterii z 97% do 56% i z powrotem wynikają z zadanych napięć testowych.

**Odczyt w Androidzie 17.** W dwóch rozruchach QEMU z kartą SD, ekranem LVDS oraz sterownikami Wi-Fi, Bluetooth i dotyku ten sam sterownik baterii odczytał rejestry wirtualnego AXP192 przez I²C. W obu próbach potwierdziliśmy start usługi Health, wyszukanie interfejsu `IHealth` przez ten sam proces i zgodny raport `healthd`.

| Stan przy starcie | Poziom | Napięcie | Prąd | Zasilacz i USB |
| --- | ---: | ---: | ---: | --- |
| Ładowanie | 97% | 4127 mV | +434 mA | Oba podłączone |
| Rozładowanie | 56% | 3850 mV | −251 mA | Oba odłączone |

**Odczyt przez Androida 17.** W dwóch osobnych uruchomieniach QEMU z ekranem LVDS sterownik płyty odczytał napięcie i prądy przez wirtualną magistralę I²C. Usługa Health i raport `dumpsys battery` potwierdziły oba stany z tabeli. W pierwszej próbie Android wykrył zasilacz i USB, w drugiej oba źródła były odłączone. Test nie wymuszał poziomu baterii poleceniami Androida.

Poziom baterii jest szacunkiem na podstawie napięcia. Pasek stanu w QEMU pokazał 97% z ikoną ładowania oraz 56% bez niej. W pierwszej próbie bez zasilacza Ustawienia uruchomiły się pod ekranem blokady. W powtórce podtrzymaliśmy ekran do chwili, gdy Android przekazał sterowanie pulpitowi. Po zwolnieniu blokady wygaszania Ustawienia pokazały 56% i „Not charging”. Ładowanie fizycznego ogniwa wymaga próby na płycie. Temperatura 0°C i stan zdrowia baterii „nieznany” to wartości zastępcze.

**Wcześniejszy test sterowników podczas startu z karty SD.** W QEMU oba warianty obrazu 15,93 GB dotarły do drugiego etapu `init` Androida 17. Pierwszy załadował monitor baterii przy wyłączonej magistrali I²C0. Drugi podłączył ten sam sterownik do symulowanego AXP192 bez linii przerwania. Od rozpoczęcia pierwszego etapu `init` do wykrycia partycji startowej po UUID zarejestrowaliśmy odczyty napięcia oraz prądu ładowania i rozładowania bez zapisu do układu. Ta próba kończy się przed odczytem przez usługę Health. Działanie ładowarki i dokładność pomiaru na tablecie wymagają osobnego sprawdzenia.

**AXP192 w QEMU.** Na wirtualnej magistrali I²C Linux 7.3.9 uruchomił sterownik AXP192 i nasz monitor baterii. Po wyłączeniu pomiaru w symulatorze monitor nadal pokazywał 4,1272 V. Po poprawce sprawdza aktualny stan przetwornika i zgłasza brak danych. Przy wszystkich aktywnych i oczekujących przerwaniach sterownik nadrzędny wykonał pięć zapisów masek oraz pięć potwierdzeń zdarzeń. Obie próby zakończył zapis polecenia wyłączenia zasilania. Przed włączeniem układu na tablecie trzeba sprawdzić, które zdarzenia ładowania i wybudzania powinny pozostać aktywne.

W QEMU usługa usypiania dostała 30 odmów odczytu liczników wybudzeń. Test nowej polityki SELinux potwierdził odczyt liczników baterii, zasilacza i USB bez prawa zapisu. W kolejnej próbie Android 17 w QEMU wykazał wszystkie trzy źródła bez odmów odczytu. Każdy licznik wskazywał zero. Na tablecie fabryczny system wykrył cztery rdzenie, z czego trzy były aktywne podczas odczytu. W symulacji kodu ARM wykryliśmy różne linie resetu rdzeni 1–3 w obu jądrach. Test kodu ARM wykazał, że przy `maxcpus=1` jądro nadal wywołuje procedurę resetu. Wariant `--boot-cpu-only` pomija tę procedurę. W QEMU z wirtualną kartą i 1 GB RAM doszedł do drugiego etapu Android init, z ostrzeżeniem o przekroczeniu czasu inicjalizacji generatora losowego. Próba na płycie pozostaje otwarta. Na tablecie przy 100% fabryczny Android zgłosił 4,166 V. Licznik przerwań zegara RTC wzrósł. Analiza sterownika z obu obrazów fabrycznych wspiera wybór zbocza opadającego na GPIO3_B3. Wybudzanie przez RTC w Androidzie 17 wymaga testu. Fabryczny system zarejestrował pracę CPU przy siedmiu częstotliwościach od 216 MHz do 1,2 GHz. Wszystkie występują w sterowniku zegara nowego jądra. Przy uśpionym ekranie limit wynosił 816 MHz. Zmiany napięcia i częstotliwości w Androidzie 17 pozostają niesprawdzone. Po poprawce etykiet SELinux w dwóch próbach QEMU zarejestrowano żądanie kanału wskazówek wydajności bez wcześniejszego błędu zapisu. Android używa ścieżki zastępczej, bo testowa usługa `IPower` nie zapewnia osobnej flagi zdarzeń. Wcześniej Android zgłaszał błąd 524 przy ładowaniu pomiaru czasu blokad uśpienia. Po poprawce jądra w QEMU przeszło 27 z 27 testów operacji atomowych. Android 17 zarejestrował oba programy pomiarowe, a usługa zasilania otworzyła ich dane. W osobnej próbie Android uruchomił odczyt informacji o buforach DMA po dostosowaniu kodu do ARM32. Dokładność pomiarów wymaga sprawdzenia. W QEMU usługa Health odczytała z symulowanego układu AXP192 4127 mV, 434 mA i szacowane 97%. Przy takim samym napięciu i prądzie fabryczny Android zgłaszał 88%. Po uruchomieniu ActivityManagera usługa BatteryService potwierdziła 4127 mV, 97% i stan ładowania przez symulowane wejścia. Temperatura pozostaje nieznana. Model baterii wymaga kalibracji. Osobno sprawdzono wybudzenie zegarem. Ładowanie, uśpienie i wybudzanie na płycie czekają na testy.

**Przerwania zegara i zasilania.** [Diagnostyka pinów HYM8563 i AXP192](polaroid/kernel/README.md#diskless-rtc-and-pmic-interrupt-pin-check) odczytuje funkcję każdego pinu i ustawienie jego wewnętrznego rezystora. W dwóch symulacjach ARM poprawnie rozróżniła zadane ustawienia przy wyłączonych kontrolerach I²C i kart pamięci. Na tablecie trzeba jeszcze sprawdzić rzeczywiste wartości, sygnały przerwań i wybudzanie.

#### Przyciski, czujniki i obrót

W teście bez dysku klient Bionic Androida 17 odebrał z wirtualnego kontrolera GPIO dokładnie jedno naciśnięcie i zwolnienie przycisku zasilania. W drugiej próbie z wirtualną kartą SD i OP-TEE narzędzie `getevent` zarejestrowało oba zdarzenia z `gpio-keys` w odstępie 100,291 ms. Konsola testowej kopii systemu wymagała członkostwa w grupie `input`. Test odbiorczy portu sprawdza osobno rejestrację tego przycisku i trzech klawiszy ADC (głośność i Wstecz). Nadal trzeba sprawdzić reakcję systemu na fizyczne przyciski i wybudzanie.

Dla 768 próbek w emulatorze fabryczny sterownik STK8312 zastosował taki sam układ osi jak kod Androida 17 (−Y, −X, −Z). Oba obrazy zawierają moduł z pełnym zakresem 256 wartości na oś. Po poprawce zakresu STK8312 w osobnym teście ARM przeszły odczyty co 20 i 40 ms, cztery obroty i dwie pozycje poziome. W pełnym systemie SELinux zablokował dostęp do kolejki czujników. Po włączeniu obsługi `memfd_class` w QEMU usługa wystartowała i do chwili ustawienia `sys.boot_completed=1` nie odnotowano tej odmowy. W pełnym Androidzie 17 w QEMU aplikacja odebrała 81 próbek z symulatora w 1,61 s. Zgadzał się wektor przyspieszenia i zakończyło się opróżnianie kolejki. W osobnej próbie Android obrócił okno aplikacji z 1024×600 na 600×1024 po włączeniu obrotu według czujnika. Aplikacja odebrała 25 próbek przed obrotem i 23 po nim. Symulator utrzymywał stałe położenie. Odczyty z fizycznego czujnika i obrót pulpitu na tablecie pozostają niesprawdzone.

#### Chrome i YouTube

W jednej próbie na pojedynczym wirtualnym rdzeniu WebView zdekodował film VP9, ale Android zgłosił błąd wyświetlania `BAD_DISPLAY`. W teście kodu kompozytora oba wątki zwalniały poprzedni bufor po przekroczeniu czasu oczekiwania. Eksperymentalna poprawka zachowuje bufor przy opóźnieniu. Przy uszkodzonym deskryptorze próbuje zastąpić klatkę i czeka na wynik tej operacji. Na komputerze przeszły próby opóźnienia, spóźnionego potwierdzenia i błędu deskryptora. W dwóch próbach Canvas na jednym rdzeniu z poprawioną usługą ARMv7 film zakończył się bez zgłoszonych błędów prezentacji LVDS i bez restartu usług audio. W obu próbach Android zakończył rozruch użytkownika przed uruchomieniem odtwarzacza.

**Pierwsza klatka pulpitu.** W próbie z wirtualnym USB bez animacji Android potwierdził aktywny pulpit. Launcher3 potrzebował 88,565 s od uruchomienia aktywności do pierwszej klatki. W dwóch próbach QEMU z kodem skompilowanym dla Cortex‑A7, z animacją i bez niej, ART uznał plik Launchera z filtrem `speed` za aktualny i pominął ponowną kompilację. Zajmuje on na dysku około 30,6 MB więcej. Bez animacji pulpit uzyskał fokus, ale później Android zakończył proces Launchera po przekroczeniu 10 s przy zwalnianiu zasobów APK. Z animacją pasek stanu nadal czekał na narysowanie podczas pierwszego pomiaru. Nie potwierdziliśmy przyspieszenia ani zmniejszenia zużycia RAM.

**Czas rozruchu w QEMU.** W próbie z wirtualnym USB Android zgłosił włączenie ekranu po 472 s z animacją i po 363 s bez niej. W równoległej powtórce było to odpowiednio 443 s i 414 s. Różnica zmalała ze 109 s do 29 s, a czasy różniły się już przed startem animacji. Na razie zachowujemy animację na tablecie. Są to pomiary emulatora, a czas rozruchu na tablecie pozostaje nieznany.

**Awaria pulpitu przy zwalnianiu grafiki.** W próbie z jednym rdzeniem Launcher3 przestał odpowiadać podczas usuwania kontekstu graficznego. W osobnym obrazie QEMU mierzymy czas oczekiwania na wątek renderujący i czas usuwania kontekstu. Test na komputerze potwierdził zachowanie kolejności rysowania i zwalniania zasobów również przy błędach pomiaru czasu.

**Priorytet grafiki w QEMU.** W [dwóch próbach z jednym rdzeniem](polaroid/android/README.md#timing-assetmanager-destruction-in-a-disposable-vm) porównaliśmy czas zwalniania zasobów między gotowością ActivityManagera a włączeniem ekranu. Najdłuższa zarejestrowana operacja trwała 2,142 s przy ustawieniach domyślnych i 0,396 s przy zwykłym priorytecie wątku RenderEngine. Drugi rozruch dotarł do włączenia ekranu o 31 s później. W obu próbach test wykrył aktywny pulpit. Do końca pierwszego pomiaru okna przy zwykłym priorytecie HWUI 12 razy nie dostał bufora na czas (9 razy w SystemUI i 3 w Ustawieniach). Przy domyślnym priorytecie takich błędów nie było. W osobnej parze prób zmieniliśmy priorytet głównego wątku SurfaceFlingera z czasu rzeczywistego na zwykły. Odczyty z obu systemów potwierdziły, że RenderEngine zachował priorytet czasu rzeczywistego. Obie próby potwierdziły aktywny pulpit. System zgłosił włączenie ekranu po 497 s z ustawieniami domyślnymi i po 524 s ze zmienionym priorytetem. Nie potwierdziliśmy przyspieszenia. Zachowujemy domyślne ustawienia dla tabletu.

**Przygotowanie testu wideo.** Przy pierwszym rozruchu Android kompilował aplikację testową przez 54,9 i 50,7 s w dwóch próbach QEMU. Przygotowaliśmy kopię z gotowymi plikami ARM. Wszystkie 153 pliki ODEX pasują do obrazów startowych. Czekamy na potwierdzenie, czy Android pominie tę kompilację.

**Pierwsza klatka VP9.** W jednej próbie w QEMU porównanie kolorów zawiodło już w Canvas, przed odczytem okna. Test z symulowanym wolnym kopiowaniem pokazał, że odtwarzacz mógł w tym czasie przejść do następnej klatki. Poprawiony test zatrzymuje film przed kopiowaniem i sprawdza jego pozycję również po odczycie.

**Rozruch z wirtualną kartą SD i ekranem LVDS.** Z eksperymentalną zmianą priorytetu finalizacji na dwóch i czterech rdzeniach Android zgłosił `sys.boot_completed=1` oraz odblokowanie użytkownika. W obu próbach zmieniła się jasność wirtualnego ekranu i przeszedł test wirtualnego USB. Na dwóch rdzeniach podczas dalszego uruchamiania usług proces `android.process.media` przestał odpowiadać. W [śladzie błędu](polaroid/android/README.md#downloadprovider-during-desktop-boot) wywołanie `DownloadProvider.insert` trwało już 13,68 s. W obu próbach zmierzyliśmy priorytet `nice=0` wątków finalizacji w system_server, SystemUI i Launcher3. Android rozesłał `BOOT_COMPLETED`, a po wybudzeniu fokus uzyskał Launcher3. Na czterech rdzeniach jądro zgłosiło trzy ostrzeżenia o zastoju RCU podczas czyszczenia TLB. W pierwszych dwóch raportach końcowy adres zakresu był ten sam, w trzecim był inny. Emulator kontynuował pracę. Android zakończył SystemUI po przekroczeniu 250 s oczekiwania na obsłużenie zmiany fokusu przez panel powiadomień. Zbieranie śladów tego procesu rozpoczęło się przed potwierdzeniem wybudzenia, choć raport pojawił się po uzyskaniu fokusu przez Launcher3. Nie ustaliliśmy związku między tymi zdarzeniami. W [osobnym teście jądra](polaroid/android/README.md#quad-core-virtual-tlb-experiment) na czterech rdzeniach QEMU mediana czasu zwalniania 4 MiB spadła z 40,95 ms do 1,67 ms. Zmienione jądro przeszło przez OP-TEE i uruchomiło Android init. Pełny test stabilności nie przeszedł. Wątek Androida obsługujący pamięć procesu utknął w innej funkcji czyszczącej TLB. Po drugiej poprawce mediana czasu zwolnienia 4 MiB pamięci procesu przez `madvise` spadła z 41,71 do 10,27 ms. W sześciu rozruchach testowych cztery wątki potwierdziły poprawność danych. Po przywróceniu sterownika grafiki powtórzyliśmy test pamięci procesu i uzyskaliśmy 55,60 oraz 10,08 ms. Pomiary dotyczą pojedynczych operacji w QEMU. Nie znamy jeszcze wpływu na stabilność Androida ani czas rozruchu tabletu.

**Zasoby pulpitu.** Zbudowaliśmy Launcher3, który zamyka parsery XML po odczytaniu układu pulpitu i folderów, również po błędzie. Testy na komputerze potwierdziły obsługę zagnieżdżonych układów. Prywatny obraz przeszedł kontrolę pakietu i obu plików ART. W QEMU poprawka nie zapobiegła awarii pulpitu. Przed błędem jedna operacja zwalniania zasobów APK trwała 27,69 s. Wątek przez co najmniej 27,63 s czekał na procesor. W dwóch obrazach testowych QEMU wszystkie 152 pliki ODEX wskazują właściwe biblioteki startowe ART. W wersji kontrolnej wątek finalizacji miał `nice=4` w system_server, SystemUI i Launcher3. Później Android zakończył SystemUI, gdy usługa ekranu blokady przestała odpowiadać. W próbie wspomaganej po zmianie priorytetu zmierzyliśmy `nice=0` we wszystkich trzech procesach. Mimo to `system_server` zakończył się po przekroczeniu 10 s w `AssetManager.finalize()`.

**Zwalnianie grafiki w QEMU.** W osobnym pomiarze Launcher3 zakończył 18 operacji usuwania kontekstu. Najwolniejsza trwała 37,88 s, w tym 37,83 s oczekiwania na pracę wątku renderującego i 48 ms usuwania. W teście na komputerze eksperymentalna wersja przekazała 64 obiekty do usunięcia po zakończeniu rysowania. W QEMU na jednym rdzeniu Launcher3 uzyskał fokus i zakończył cztery takie operacje. Później proces zakończył się po przekroczeniu 10 s w `ApkAssets.finalize()`. W kolejnej próbie najwolniejsze zakończone zwalnianie APK w Launcher3 trwało 3,02 s. Wątek czekał na procesor przez co najmniej 2,98 s. SystemUI przekroczył limit 10 s w `PathParser.PathData.finalize()`. Nie mamy pomiaru czasu oczekiwania dla tej awarii. Pulpit nadal jest niestabilny.

**Pierwsze próby wideo.** W QEMU odczyt z `SurfaceView` potwierdził cztery klatki H.264. Na jednym i dwóch wirtualnych rdzeniach WebView odtworzył lokalny wyciszony film VP9. Pierwsza i ostatnia klatka w Canvas miały oczekiwane kolory. W oknie Androida wszystkie 60 próbek pierwszej klatki miało błędne kolory. Siatka 36 punktów wykryła różnice nawet wewnątrz jednobarwnego pola. W próbie kontrolnej w tym samym oknie wzór z Canvas był prawidłowy po trzech błędnych odczytach filmu. Na dwóch rdzeniach po potwierdzeniu pulpitu wystartował test filmu, ale przed pomiarem kolorów upłynął limit czasu emulatora. W osobnej próbie kontroler WIN0 odczytał dwa różne obrazy ekranu. SystemUI przestał odpowiadać przed startem filmu, więc nie udało się potwierdzić jego kolorów. Z pierwszych 10 prób na czterech rdzeniach po przywróceniu węzła graficznego 8 dotarło do testu WebView. W 7 Canvas potwierdził pierwszą klatkę. Żadna próba nie potwierdziła obu klatek w oknie. Trzy zakończyły się po 60 niezgodnych odczytach, a pięć przekroczyło limit czasu. W 6 z 8 prób Android ponownie uruchomił usługę audio.

**Diagnostyka Bluetooth i dźwięku.** W dwóch rozruchach z pomiarem czasu Bluetooth Android ukończył rozsyłanie `BOOT_COMPLETED`. W obu testach rejestracja adaptera i zapytanie o dostępność skanowania BLE trwały poniżej 0,4 s. To wywołania systemowe. Łączność radiowa pozostaje do sprawdzenia na tablecie. W próbie z wirtualną kartą audio po starcie WebView usługa `audioserver` zrestartowała się po przekroczeniu limitu 5 s przy pobieraniu listy portów.

**Rozruch z testem Opus.** W pierwszej próbie jeszcze przed uruchomieniem WebView usługa `audioserver` przekroczyła limit 5 sekund podczas pobierania strategii audio. Android uruchomił usługę ponownie. W kolejnym rozruchu ze skróconą blokadą zapytanie zajęło około 25 ms i usługi audio nie zrestartowały się. Jedna próba nie rozstrzyga, czy zmiana usuwa problem.

**Pamięć współdzielona audio.** W dwóch próbach QEMU SELinux zablokował zapis aplikacji do pamięci usługi audio. W rozszerzonym logu `AudioTrack` nie uzyskał bloku sterującego i AAudio nie otworzyło strumienia. Po włączeniu osobnej klasy `memfd` przy aktywnym SELinux strumień AAudio otworzył się i wznowił odtwarzanie. Obie klatki w oknie przeszły kontrolę. Po wznowieniu licznik AudioTrack wskazał 1 472 460 i 1 476 922 ramki w dwóch próbach. Nie wiemy jeszcze, ile zawierało właściwy sygnał. W obu próbach zmiana jasności z 75% na 50% przekroczyła limit.

**Pomiar miksera w QEMU.** W próbie z 1 GB RAM WebView odtworzył film do końca, a po wznowieniu AudioTrack zgłosił 1 396 606 ramek. Miernik zarejestrował 319 wywołań, których nie umiał sklasyfikować. Obsługiwał tylko PCM16 i zwracał ten sam komunikat przy błędzie zapisu oraz innym formacie. Podświetlenie osiągnęło 75% po limicie testu. W kolejnej próbie kontrolnej potwierdziliśmy pulpit i trzy poziomy jasności. Z wirtualną kartą dźwiękową PWM osiągnął 1390 taktów w trakcie dodatkowych odczytów, ale Android nadal zgłaszał trwającą zmianę. Test 75% pozostał niezaliczony.

**Dźwięk po wznowieniu filmu.** W QEMU z 1 GB RAM mikser przyjął 774 144 ramki stereo PCM16 przy 44,1 kHz. Wśród 175 pełnych bloków po 100 ms wykryliśmy 19 z tonem 440 Hz, 18 z tonem 880 Hz, 133 z ciszą oraz 5 innych. Oba tony wystąpiły w pierwszych pięciu sekundach. Usługa audio zgłosiła pominięcie 180 224 ramek. Nie wiemy, ile z nich zawierało sygnał. Obraz przeszedł obie kontrole, ale brak potwierdzenia aktywnego odtwarzacza oznacza niezaliczony test.

W kolejnej próbie QEMU osobny wątek odebrał potwierdzenie aktywnego odtwarzacza. Mikser ponownie wykrył oba tony. Po wyłączeniu celowego pomijania transferów kolejka wyjściowa nadal odrzuciła 14 bloków po 4096 ramek. Odtwarzacz zgłosił koniec filmu, ale upłynął limit czasu przed kontrolą ostatniego obrazu na ekranie. Test pozostaje niezaliczony.

Po dodaniu ponowień zapisu mikser rozpoznał po 19 bloków z każdym tonem. Od wznowienia filmu do zamknięcia urządzenia audio sterownik zgłosił zero pominięć i zero odrzuconych ramek. To pojedynczy wynik z QEMU. Android potwierdził aktywne odtwarzanie, a film się zakończył. Przed upływem limitu 600 s zabrakło potwierdzenia ostatniego obrazu przez PixelCopy.

**Odtwarzacz uruchamiany razem ze stroną.** W kolejnej próbie QEMU WebView potwierdził oba obrazy i dekodowanie Opus, a Android zgłosił aktywne odtwarzanie. Od startu aplikacji do wyniku minęło 456 s czasu emulatora, w tym inicjalizacja WebView i kontrole obrazu. Sam film ma 4 s. Mikser rozpoznał po 19 bloków z każdym tonem. Sterownik ponownie nie zgłosił strat. W sygnale miksera między blokami z tonami było jednak co najmniej 400 ms ciszy, a w poprzedniej próbie 300 ms. Na komputerze żaden ze 40 bloków z pliku APK nie był pusty. Nie ustaliliśmy jeszcze źródła przerw. Test jasności 50% zakończył się przed ustawieniem właściwego wypełnienia PWM.

**Pomiar bufora przed miksowaniem.** W następnej próbie Android 17 przeszedł w QEMU obie kontrole pulpitu, wszystkie trzy ustawienia jasności oraz test VP9 i Opus przez lokalny HTTP. W pierwszej sekundzie mikser dwukrotnie zastał pusty bufor. W drugiej przyjął wszystkie 11 porcji bez niedoboru ramek, a mimo to dwa bloki po 100 ms zawierały ciszę. Późniejszy błąd zapisu 4096 ramek wystąpił za mikserem. Nie wyjaśnia wcześniejszej ciszy.

**Cisza na wejściu AudioFlinger.** W dwóch kolejnych próbach w QEMU zmierzyliśmy w buforze AudioTrack odpowiednio 52 513 i 58 789 kolejnych zerowych próbek między fragmentami sygnału (1,09 i 1,22 s przy 48 kHz). FFmpeg na komputerze zdekodował ten sam plik z aplikacji do 192 000 próbek zmiennoprzecinkowych bez zer. Przerwa występuje już przed miksowaniem. Próba porównawcza nie pozwoliła ocenić wpływu zmiany prędkości. Film załadował się bez uruchomienia ścieżki spowolnionego startu i pozostał na ekranie z przyciskiem odtwarzania.

Obie próby zakończyły się błędem czasu oczekiwania po zdarzeniu `ENDED`. W pierwszej jądro zgłosiło też podczas startu długi zastój RCU. W drugiej test nie potwierdził w terminie powrotu jasności do 50%. Wyniki dotyczą emulatora.

**Pomiar bezpośrednio u odtwarzacza.** W próbie pokazanej na dwóch kolorowych zrzutach w galerii pierwsze 288 000 ramek z 36 wywołań AAudio dało te same wyniki co pomiar na wejściu miksera. Między pierwszą a ostatnią niezerową próbką nie było ciągów zer. Sterownik audio nie zgłosił pominiętych ani odrzuconych ramek. Test multimediów przeszedł. Pełny test rozruchu nie przeszedł, bo Android zakończył rozsyłanie `BOOT_COMPLETED` już podczas pierwszej kontroli pulpitu. Obie kontrole potwierdziły fokus Launcher3.

**Film ze ścieżką Opus.** Przygotowaliśmy osobny test WebView bez wyciszenia filmu. Na komputerze po dekodowaniu sprawdziliśmy 192 000 próbek i zmianę tonu z 440 na 880 Hz po dwóch sekundach. Odtwarzanie przez głośniki i słuchawki wymaga osobnego testu na tablecie.

**VP9 przez HTTP w QEMU.** W drugiej próbie po starcie pulpitu WebView pobrał cały wyciszony film z serwera na `127.0.0.1` w odpowiedzi HTTP 206. Pierwsza i ostatnia klatka w oknie miały poprawne kolory. Próba od uruchomienia aplikacji do wyniku trwała około 468 sekund czasu emulowanego z oczekiwaniem na pomiary. Nie sprawdziliśmy płynności ani połączenia z internetem.

**Udana próba VP9 w QEMU.** W kolejnej próbie dodaliśmy do pliku WebM jawne oznaczenia barw podstawowych BT.709 i funkcji przejścia sRGB. Osiem pakietów VP9 i ich znaczniki czasu pozostały identyczne. Po zakończeniu rozruchu Androida 17 aplikacja odtworzyła cały wyciszony film 160×96. Canvas i PixelCopy potwierdziły oba wzory bez błędów kolorów. Od uruchomienia aplikacji do wyniku upłynęło 410,56 s w emulatorze, wliczając start WebView oraz zatrzymanie filmu na czas odczytu. To pojedynczy wynik. Nadal trzeba sprawdzić płynność, inne pliki i fizyczny ekran.

**Błąd obrazu w oknie WebView.** Domyślne i programowe rysowanie warstwy WebView dało po 60 błędnych odczytów pierwszej klatki na dwóch wirtualnych rdzeniach. W obu próbach okno zachowało fokus i kopiowanie obrazu się udało. Dla nierozpoznanych błędów domyślnego wariantu test sprawdza teraz 36 punktów obrazu. Na komputerze wykrył wszystkie 14 celowych zniekształceń w ośmiu klatkach VP9. W osobnej próbie odtwarzacz zatrzymał film na pierwszej klatce zgodnie z planem testu. Canvas pokazał oczekiwane kolory. Wszystkie 60 odczytów przez `PixelCopy` zakończyło się sukcesem technicznym, ale żaden nie potwierdził wzoru w aktywnym oknie. Odtwarzacz nie wznowił filmu. W próbie z wirtualnym USB wszystkie 49 odczytów okna również dało inny obraz niż oczekiwany. W kolejnej próbie wszystkie 60 odczytów znów dało błędny obraz. Pierwsza próbka nie pasowała do żadnego ze sprawdzanych wzorców błędów (m.in. zamiany kanałów, obrotu i konwersji barw). Na dwóch rdzeniach po trzech nieudanych porównaniach filmu test pokazał sprawdzoną klatkę z Canvas w tym samym oknie. Tym razem odczyt potwierdził wzór. W równoległej próbie bez podmiany klatki wszystkie 60 próbek filmu było błędnych. Dwa nowe warianty testu czekają odpowiednio na rozpoczęcie odtwarzania i przekazanie klatki do kompozytora. Oba nadal wymagają poprawnych kolorów w oknie Androida. Pierwsza próba przekroczyła limit czasu przed pierwszą klatką. Druga zakończyła się przed uruchomieniem odtwarzacza, gdy system zamknął proces SystemUI po braku odpowiedzi dostawcy danych. W kolejnej próbie pulpit był widoczny, ale przed uruchomieniem filmu proces systemowy zgłosił błąd podczas zwalniania zasobów przez `AssetManager`. Przekroczył limit 10 s. W osobnym pomiarze zwalnianie zasobów zajęło 6,365 s, z czego wątek spędził na procesorze tylko 409 µs. W kolejnej próbie z jednym wirtualnym rdzeniem licznik jądra pokazał, że przez co najmniej 2,1409 s z 2,1420 s wątek czekał na przydział procesora. Pomiar dotyczy zakończonej operacji. Przyczyna wcześniejszego przekroczenia 10 s nadal wymaga potwierdzenia. W dwóch próbach Launcher3 zakończył pracę przed uruchomieniem filmu. W jednej system zgłosił przekroczenie czasu przy zwalnianiu zasobów `ApkAssets`, w drugiej przy usuwaniu kontekstu graficznego `HardwareRenderer`.

**Stabilność pulpitu w QEMU.** W próbie z powiadomieniem o pierwszej klatce Android ukończył rozruch i dwukrotnie potwierdził fokus Launcher3. Później panel powiadomień przestał odpowiadać, a WebView nie zgłosił klatki w wyznaczonym czasie. W osobnej próbie SystemUI przekroczył 5 s oczekiwania na utworzenie komponentu menedżera okien. W pierwszym rozruchu ze wspólnym wątkiem SystemUI i WM Shell obie kontrole pulpitu przeszły. Jeden pomiar nie rozstrzyga o stabilności.

**Kolory w oknie WebView.** Po ustawieniu szerokości strony na szerokość urządzenia pierwszy pomiar potwierdził 9 z 36 punktów. Żaden nie miał koloru tła ani innej ćwiartki. Wszystkie 60 prób odczytu okna zakończyło się niezgodnością. Osobna próba z wcześniejszym rozpoczęciem odtwarzania przekroczyła limit czasu przed potwierdzeniem renderowania. W obu próbach usługi audio działały bez restartu.

**Przetwarzanie kolorów w QEMU.** W teście jednej funkcji Mesa wariant ARMv7 NEON przetwarzał mieszane dane 3,05 razy szybciej i zwracał identyczne bajty. Obraz Androida z nową biblioteką przeszedł testy EGL. Nie zmierzyliśmy jeszcze wpływu na płynność pulpitu ani na pracę tabletu.

**Dopełnienie wierszy wideo.** W osobnym teście EGL w QEMU sprawdziliśmy bufory YV12 o wymiarach filmu WebView (160×96). W czterech parach klatek wszystkie 122 880 pikseli miały oczekiwane kolory. Zmiana dopełnienia wierszy z samych zer na 0xff dała identyczny obraz. Test wykrył celową zamianę kanałów U i V. Nadal nie wiemy, czy WebView korzysta z tej samej ścieżki.

W teście porównującym film z widocznym elementem Canvas upłynął limit czasu po pierwszym niezgodnym odczycie okna, przed przełączeniem obrazu. W osobnej próbie z USB wszystkie 32 odczyty były niezgodne. Dwie kolejne próby zakończyły się awarią procesu systemowego lub Launchera przed uruchomieniem odtwarzacza.

Przygotowano test instalacji i dostępności obu aplikacji w menu Androida. Po wybudzeniu pulpitu w QEMU Android 17 zainstalował i uruchomił naszą aplikację jako zwykły pakiet użytkownika. Kopia w `/data/app` była identyczna z podpisanym APK. Po włączeniu AIDL i obsługi `memfd_class` przy aktywnym SELinux aplikacja zdekodowała programowo cztery klatki H.264 (320×192). Zgadzały się wartości YUV i znaczniki czasu. W drugiej próbie po wybudzeniu pulpitu aplikacja wysłała obraz do `SurfaceView`. Za pomocą `PixelCopy` sprawdziła kolory w 237 632 punktach czterech klatek z pominięciem granic pól. Próba nie mierzy płynności i nie obejmuje fizycznego ekranu ani transmisji z sieci. Otwieranie stron i odtwarzanie filmów wymagają oddzielnych prób. W QEMU po zakończeniu rozruchu WebView wyświetlił lokalną stronę zarówno z 512 MiB, jak i z 768 MiB zRAM. W obu próbach test potwierdził cztery kolory i powrót tego samego procesu pulpitu na pierwszy plan. Wynik przy 512 MiB jest niestabilny. Wcześniej wszystkie 32 odczyty dawały jednolity kolor, a w udanej próbie obraz zgadzał się po 8 błędnych odczytach. Pierwsza próba odtworzenia lokalnego wideo VP9 przekroczyła limit 10 minut. W trybie diagnostycznym WebView potwierdził kolory pierwszej i końcowej klatki, postęp czasu i koniec filmu. Test trwał 302 s. Po zamknięciu widoku Chromium zgłosił utratę kontekstu graficznego. W następnym rozruchu ta sama aplikacja odtworzyła film dwukrotnie. Po zakończeniu pierwszego procesu renderującego otworzyła nowy widok. Cała próba z dwuminutową przerwą trwała 349 s. Chrome, YouTube i odtwarzanie filmów przez Wi-Fi wymagają osobnych testów.

#### Magazyn kluczy Androida

W trzech uruchomieniach Androida 17 w QEMU bez wirtualnego generatora sprzętowego usługa `prng_seeder` obsłużyła po 257 połączeń. W osobnym teście na dwóch kompilacjach jądra ARM przed startem usługi czekało już 16 połączeń. W obu próbach wszystkie 513 żądań otrzymało pełną odpowiedź. Test dotyczy dostępności usługi. Nadal trzeba potwierdzić jakość źródła losowości na RK3126.

**Obraz bez KeyMint** zatrzymuje się z błędem `HARDWARE_TYPE_UNAVAILABLE`. **Pełna kopia obrazu w QEMU z testową usługą OP-TEE** przeszła przez `earlyBootEnded` i aktywację APEX. KeyMint przyjął skrót modułów. Do startu procesów Zygote i SurfaceFlinger nie zaobserwowano awarii `keystore2`. W pełnym obrazie testowym `keystore2` użył klucza HMAC wczesnego rozruchu, a `odsign` utworzył osobny klucz HMAC. Po dodaniu obsługi RSA-2048 i certyfikatu X.509 usługa `odsign` zakończyła podpisywanie. Android potwierdził udaną weryfikację w dwóch rozruchach z pustą partycją danych. Klucze są dostępne tylko do wyłączenia maszyny wirtualnej. **Osobny test ARM32 z OP-TEE** potwierdził uruchomienie sześciu usług, blokadę zmian po `earlyBootEnded` i uzgadnianie sekretu przez oryginalny `keystore2` z Androida 17. W uzgadnianiu uczestniczyła jedna usługa z kluczem na czas rozruchu. Po wywołaniu `vdc keymaster earlyBootEnded` przez Androida nowa sesja OP-TEE potwierdziła zakończenie wczesnego rozruchu. Po aktywacji trzech modułów APEX przez `apexd` magazyn kluczy wysłał prawidłowy skrót ich nazw i wersji. KeyMint odrzucił zmianę skrótu w trakcie rozruchu. Klient testowy przekazał też 64 bajty danych losowych do OP-TEE. Ten wariant zgłasza ochronę programową. Test przez Binder potwierdził import AES-256 i odszyfrowanie danych w trybie GCM. Zmieniony znacznik uwierzytelniający został odrzucony. Klucze nie przetrwają restartu. W QEMU kod Rockchipa z wirtualnym kontrolerem przerwań przekazał sterowanie Linuksowi. W dwóch wersjach jądra klient Androida 17 i OP-TEE zmieściły się łącznie w 1 GiB RAM. Linux widział 1008 MiB, pozostałe 16 MiB przeznaczono na OP-TEE i komunikację. KeyMint zachował stan `earlyBootEnded` po ponownym połączeniu. Na wirtualnej karcie SD w tym samym limicie RAM klient połączył się z usługą `keystore2` z Androida 17. Usługa działała do zamknięcia systemu. W pełnym obrazie z tym podziałem RAM OP-TEE potwierdziło przyjęcie skrótu modułów, a Android uruchomił Zygote i SurfaceFlinger. W kolejnej próbie w tym limicie pamięci przeszły trzy autotesty BoringSSL i weryfikacja odsign. Zmieniały się klatki ekranu i wystartował system_server. Nowe jądro SD z obsługą OP-TEE połączyło klienta z keystore2 w teście z wirtualnym monitorem. Bez monitora symulacja płyty doszła do montowania /data i startu usług servicemanager oraz logd. W QEMU z adresami RAM i jądra RK3126 klient połączył się z keystore2, a pełny obraz uruchomił procesy Zygote i SurfaceFlinger. Usługa prng_seeder zawiesiła się po upływie czasu oczekiwania na /dev/hw_random. Kontroler przerwań pozostał wirtualny. Wariant monitora z fizycznym kontrolerem przerwań sprawdzono tylko po kompilacji. Na RK3126 nadal trzeba potwierdzić izolację pamięci, obsługę OP-TEE i trwałe przechowywanie kluczy. Na tablecie fabryczny Linux zgłasza jeden bank RAM bez rezerwacji w testowanym zakresie. Oba fabryczne moduły OP-TEE są 64-bitowe.

#### Pamięć wewnętrzna i odzyskiwanie

**Kopia danych przed awarią.** Porównaliśmy oba archiwa z dwoma odczytami z tabletu i czterema spisami metadanych. W [próbie odtworzenia na ARM](polaroid/README.md#rehearsing-logical-userdata-restoration) zapisaliśmy 833 wpisy na wirtualnym dysku ext4. Po kolejnym rozruchu wszystkie wpisy przeszły kontrolę tylko do odczytu. Kopia nie obejmuje zmian po awarii. Nadal brakuje potwierdzonej możliwości przywrócenia systemu na sprzęcie.

**Nie przywracaj MiniLoadera z partycji `backup`.** W kopii eMMC wszystkie pięć bloków identyfikacyjnych zawiera te same sekcje `FlashData` i `FlashBoot` co plik porównawczy 2.25 z 27 maja 2015 r. Pakiet z partycji `backup` pochodzi z 31 października 2014 r. i ma wersję 2.19. Oba mają poprawną sumę CRC. W osobnym teście odtworzyliśmy z plików Rockchipa wszystkie cztery sekcje pakietu 2.25, w tym obie sekcje USB. Zgodność uzyskaliśmy z inicjalizacją DDR 2.03. Wersja 2.05 wskazana w konfiguracji producenta dała inne dane. Nagłówki pakietów różnią się. W emulacji fabryczny U-Boot po żądaniu MaskROM zapisał znacznik w dwóch rejestrach i zażądał resetu. Zwykły restart ominął oba zapisy znacznika. Do emulowanego U-Boota przekazaliśmy też polecenia przechwycone z używanej wersji `rkdeveloptool`. Program wysłał do symulatora obie sekcje USB pakietu 2.25 z poprawnymi sumami CRC. Zgłosił błąd po odrzuceniu resetu, błędzie pierwszego transferu i skróceniu drugiego etapu. Ta ścieżka wymaga już działającego U-Boota. Nie sprawdziliśmy, czy po resecie tablet zgłosi się przez USB w trybie MaskROM.

eMMC zgłasza błędy odczytu i zapisu. W trakcie pracy fabrycznego Androida dziennik partycji danych wykonał dwie transakcje w 108 s. W kolejnym pomiarze przez pierwszą minutę nie było zapisów, a po 335 s licznik transakcji wzrósł o dwa i przybyły 272 zapisane sektory. Nie potwierdza to trwałości zapisów po restarcie. Sprawdzono kopie danych. Sumy kontrolne obrazów `boot` i `recovery` różnią się od zapisanych w fabrycznym skrypcie. Przyczyna jest nieznana. Dwa odczyty uszkodzonej biblioteki mDNS zachowały tę samą datę kompilacji, inną niż w kopii użytej do naprawy. W QEMU fabryczny Android zamontował odtworzony system tylko do odczytu i trzy puste partycje. Ponowne montowanie danych zadziałało po usunięciu opcji F2FS z testowego ramdysku dla ext4. Po dodaniu wirtualnego ekranu fabryczny system rozpoznał 1024×600, ale 13 kolejnych procesów SurfaceFlingera zakończyło się błędem konfiguracji EGL. W symulacji fabrycznego U-Boota sygnał zwiększania głośności przy zasilaniu USB wybierał RockUSB, a bez niego recovery. Na tablecie zmierzyliśmy tylko stan spoczynkowy przycisków. Ta ścieżka wymaga działającego U-Boota. Nowe jądro SD przekazuje żądania restartu do RockUSB, recovery i Fastboot. W emulacji wartości zgadzały się z fabrycznym jądrem i U-Bootem. Odtworzenie na urządzeniu pozostaje niepotwierdzone.

</details>

> **Uwaga.** Poniższe instrukcje Buildroot i flashowania dotyczą wyłącznie Denver TAQ-102. Nie używaj ich na Polaroidzie.

---

# TAQ-102

Turning a Denver TAQ-102 tablet — Rockchip RK3126C, 1 GB RAM, LVDS 1024×600 —
into a Linux appliance that boots straight into one application.

Two patches that came out of this port are applied to the rtw88 maintainer
tree; see "Upstream" at the end of this file. The reasoning behind every
decision here, in the order it was learned, is in `docs/journal.md`.

This repo holds the Buildroot `br2-external` tree for the userspace, and since
2026-09-03 the scripts, patches and device tree that build our own 4.4.167
kernel for it (see "Building the kernel" and everything after "The display").
The first milestone ran under the stock vendor kernel 4.4.103, which already
drove the panel, the touch controller, the PMIC, KMS and the Mali-400 on this
board; the stock-kernel rescue image is still what `recovery` holds.

## Building

Buildroot needs a Linux host; macOS is not supported. The build runs in an
OrbStack machine, with the source tree read from the Mac and the output on the
machine's own disk.

```sh
orb create ubuntu taq102          # once
orb -m taq102 -u root bash -lc '
  apt-get update
  apt-get install -y build-essential file bc bzip2 cpio git rsync unzip wget \
                     perl python3 patch tar gzip libncurses-dev flex bison \
                     texinfo gawk ca-certificates
  update-alternatives --install /usr/bin/install install /usr/bin/gnuinstall 100
  git clone https://gitlab.com/buildroot.org/buildroot.git /work/buildroot
  cd /work/buildroot && git checkout 2026.02.3
'

orb -m taq102 -u root bash -lc '
  cd /work/buildroot
  export BR2_EXTERNAL=$HOME/taq102/br2-external
  make O=/work/output taq102_defconfig
  make O=/work/output -j8
'
```

Output is `/work/output/images/rootfs.cpio.gz`, about 1 MB against a 64 MB
recovery partition.

## Three things that will bite a fresh host

Each cost a failed build on 2026-09-02, and each is fixed in the tree rather
than in someone's shell history.

**Ubuntu 26.04 ships uutils, not GNU coreutils.** Buildroot refuses its
`install` outright, citing
[uutils/coreutils#12166](https://github.com/uutils/coreutils/issues/12166). The
`update-alternatives` line above is Buildroot's own suggested fix and is not
optional.

**C23 made `constexpr` a keyword.** Linux 4.4's `scripts/unifdef.c` uses it as a
variable name, and GCC 15 defaults to `gnu23`, so the headers package fails to
configure. `patches/linux-headers/0001-*.patch` renames it. This is the price of
pinning headers to the version the device actually runs, and it is worth paying:
`libdrm` built against headers describing ioctls a 4.4 kernel does not have is
exactly the mismatch that fails silently at runtime.

**Pinning the header version is not enough; the series must be declared too.**
`BR2_DEFAULT_KERNEL_VERSION="4.4.302"` alone leaves
`BR2_TOOLCHAIN_HEADERS_AT_LEAST` at its `2.6` default, and the strict check then
refuses the build with *"expected 2.6.x, got 4.4.x"*. Both
`BR2_PACKAGE_HOST_LINUX_HEADERS_CUSTOM_4_4=y` and the version string are needed.

## What the stock kernel forces on this image

Read from `/proc/config.gz`, recovered from the running tablet while Android was
still intact:

- **gzip is the only initramfs compression that works.** `CONFIG_RD_GZIP=y`;
  `RD_LZO`, `RD_LZ4` and `RD_XZ` are all unset.
- **`/init` must mount devtmpfs itself.** `CONFIG_DEVTMPFS=y` but
  `CONFIG_DEVTMPFS_MOUNT` is not set.
- **There is no console but the USB gadget.** `CONFIG_VT` is unset and there is
  no framebuffer console, so the kernel cannot print to the tablet's own panel;
  the physical UART2 pads have not been located. `CONFIG_USB_F_ACM=y` and
  `CONFIG_USB_CONFIGFS_ACM=y`, with a UDC at `10180000.usb`, are what make a
  console possible at all — which is why `/init` raises the ACM gadget before
  anything that can fail, and reports either outcome on `/dev/kmsg`.
- **No overlayfs, no squashfs.** A writable layer has to be tmpfs or ext4.

## The GPU

The stock kernel already carries the `mali-utgard` kernel driver for the
Mali-400 MP2 built in (`CONFIG_MALI400=y`), loads it at 2.64 s and exposes it as
`/dev/mali`. Only the user-space half was missing, and it is a blob: **r7p0**,
the version Android on this tablet reports in `ro.hardware.egl`
(`r7p0-00rel1-5-25`), taken from Rockchip's `libmali` mirror in its **GBM**
flavour, since there is no X11 and no Wayland here.

Measured on the device, 2026-09-02:

```
# glcube
gbm backend: drm
EGL 1.4 ARM
GL_RENDERER: Mali-400 MP
GL_VERSION: OpenGL ES 2.0
KMS up: 1024x600@56 on connector 55
54.3 FPS
```

54.3 FPS against a 56.14 Hz panel is the page flip waiting for vblank, with the
GPU still at its lowest 200 MHz devfreq step.

Three things the blob forces, each of which cost a build:

- **glibc, not musl.** The blob is `arm-linux-gnueabihf`, needs `GLIBC_2.4`
  symbols and links `libpthread.so.0`, `librt.so.1` and `libdl.so.2`. That is
  why the toolchain in `taq102_defconfig` changed, and why `BR2_ARM_EABIHF` is
  now explicit.
- **It leaves six OpenSSL symbols undefined** — `BN_bin2bn`, `BN_new`,
  `BN_set_word`, `RSA_new`, `RSA_public_decrypt`, `RSA_size` — because on
  Android they came from the process's own libcrypto. Nothing resolves them
  here, so `openssl` is a dependency and `patchelf --add-needed libcrypto.so.3`
  is part of the install.
- **It carries no SONAME at all**, so `patchelf --set-soname libmali.so.1`
  comes first, before the symlinks everything else links against.

Buildroot's own `rockchip-mali` package installs the Bifrost G31 blob and cannot
be pointed at another GPU, which is why `package/mali-utgard` exists. Its
`kmscube` package is no use either: it requires `gbm_bo_get_modifier`, which a
2016 Utgard GBM does not have. `glcube` in `src/` is the replacement — EGL/GLES2
on a GBM surface, `drmModeSetCrtc` once and `drmModePageFlip` after that, with
the touchscreen spinning the cube.

## Building the kernel

`tools/build-kernel.sh` builds the vendor 4.4.167 tree
(`54shady/qop_kernel`) and this board's DTB, inside the same VM, from a
`.config` given as `CONFIG=`. Run it there, never on macOS.

The script exists because seven separate things in that tree or its host break
a modern build, and each one fails as something else: `sudo -E` is ignored so
the architecture silently becomes the VM's own arm64; `scripts/` wants a
`python` on PATH; `scripts/dtc` needs `-fcommon`; **`scripts/gcc-wrapper.py` is
Rockchip's own wrapper that deletes the object and aborts on any warning
outside a GCC 6 whitelist**, so `error, forbidden warning:` is not a compiler
error and is bypassed by overriding `CC` on the make line; newer GCC warnings
are demoted with `KCFLAGS`; binutils >= 2.36 rejects `.section "...", #alloc`
in favour of quoted flags, at 33 sites in `arch/arm`; and
`drivers/media/i2c/sc031gs.c` calls a symbol this tree does not define, so the
driver is dropped from its Makefile rather than from `.config`, which
`default y` would undo on the next `olddefconfig`.

## Host tools

Neither is in Homebrew and both are fetched into `tools/vendor/`, which is not
tracked. `tools/get-rkdeveloptool.sh` builds rkdeveloptool 1.32 with the one
warning Clang makes fatal demoted; `tools/get-mkbootimg.sh` pulls AOSP's
`mkbootimg.py` plus the `gki` module it imports unconditionally.

## Flashing

`tools/make-recovery.sh` packs `rootfs.cpio.gz` into a recovery image with the
stock kernel and `second` blob and the offsets read from the stock image;
`tools/flash-recovery.sh` writes it and sets the bootloader control block.

Both take LBAs in **parameter coordinates**, which is what `rkdeveloptool`
speaks: recovery at 196608, the BCB at 24608. Addressed from inside a running
system on the raw device those are **8192 sectors higher** — recovery at 204800,
the BCB at 32800 — because the parameter block's offsets are relative to the end
of the 4 MB reserved region. Confirmed on the device on 2026-09-02 by reading
`boot-recovery` out of sector 32800 and ARM code out of 24608, which is `trust`.

Loader mode no longer requires Android. `/usr/sbin/reboot-loader` calls
`reboot(LINUX_REBOOT_CMD_RESTART2, "loader")`, which BusyBox's `reboot` applet
cannot do, and the device comes back as `2207:310d` for `rkdeveloptool`. This
matters because booting Android restores the stock recovery partition from
`recovery-from-boot.p` and silently undoes a flash.

### Mainline desk image (v89)

The desk itself is [spectalive/dmxdesk](https://github.com/spectalive/dmxdesk),
split out of this repository on 2026-09-26 with its history. Its tag is pinned
once, as `DMXDESK_VERSION` in `br2-external/package/dmxdesk/dmxdesk.mk`;
`tools/get-dmxdesk.sh` checks that tag out into `tools/vendor/dmxdesk/` for the
scripts below, and `DMXDESK_DIR` points them at a local checkout instead.

`tools/make-desk-ramdisk.sh <base.cpio.gz> <out.cpio.gz>` adds the desk to an
existing mainline ramdisk. It runs `tools/build-dmxdesk.sh` if `output/dmxdesk`
is missing; explicitly rebuild first to refresh an existing binary. It preserves
the original cpio bytes, appends a root-owned `newc` overlay, and compresses both
archives in one gzip stream. The diagnostic `/init`, modules, fonts and all
unrelated contents and modes survive. Existing output files are refused.

The overlay installs `/usr/bin/dmxdesk`, `/usr/bin/taq102-desk`, the updated
`taq102-app`, the updated `/usr/sbin/taq102-wifi` (the base rootfs predates its
saved-MAC fix), `/usr/share/dmxdesk/vibra.desk.json` and a `VERSION` line with the
workspace SHA256, the dmxdesk checkout's HEAD, dirty state and map-file SHA256. The launcher
waits for `silead_ts` and `rk805 pwrkey` by name; the master remains in
`/data/desk.conf`, and output remains in `/data/log/taq102-app.log`, which
`/usr/bin/taq102-logcap` (also in the overlay) rotates to `taq102-app.log.1` at
4 MiB, so at most 8 MiB of the newest output stays on `/data`.

This is the v89 recipe; use unused output filenames for another build. The
`second-v88-logo-palette` file was extracted from v88's Android boot header.

```sh
gate=/Volumes/Datos4TB2/denver-taq102/gate3-build
tools/build-dmxdesk.sh
tools/make-desk-ramdisk.sh "$gate/rootfs-v87-sleep-logo.cpio.gz" "$gate/rootfs-v89-desk.cpio.gz"
KERNEL="$gate/zImage-7.3.0-rc2-v86-pci-only-0301" \
SECOND="$gate/second-v88-logo-palette" MKBOOTIMG=tools/vendor/mkbootimg.py \
sh tools/make-recovery.sh "$gate/rootfs-v89-desk.cpio.gz" "$gate/recovery-taq102-v89-desk.img"
```

The next full mainline Buildroot build selects the `dmxdesk` package, which
downloads the pinned dmxdesk release and cJSON 1.7.19 (both checked against
`dmxdesk.hash`). It and `tools/build-dmxdesk.sh` compile the same
`src/dmxdesk.sources` with the same flags. To validate packaging without
rebuilding the rootfs, enable `BR2_PACKAGE_DMXDESK` in the existing
configuration, run `olddefconfig`, then:

```sh
orb -m taq102 -u root bash -lc 'cd /work/buildroot && make O=/work/output-mainline dmxdesk'
```

`taq102-app` prefers the executable desk launcher, honors `TAQ102_APP`, and
switches to glcube after five desk exits. The cube then has its existing
five-attempt budget; the desk is not retried during that boot. Vendor images
without the package keep the previous cube behavior. Both rescue paths remain.
`python3 tests/boot/desk_boot_test.py` checks these paths and input discovery
with local fakes; it does not substitute for a hardware boot test.

**Owner acceptance remains:** start the loader watcher on the Mac, then enter
loader mode from the running tablet with `devmem 0x100a0038 32 0x5242C301; reboot`.
No flashing was performed while preparing v89.

```sh
tools/loader-watch.sh recovery /Volumes/Datos4TB2/denver-taq102/gate3-build/recovery-taq102-v89-desk.img
```

Verify the desk after a cold boot. Kill `dmxdesk` once per restart, five times:
the first four exits should restart it, and the fifth should leave glcube with
its control centre available. Check the log and SSH access, then cold boot
again to confirm the desk is selected anew.

## Where the image lives now

Since 2026-09-02 the same image is written to **both** `boot` and `recovery`,
and the bootloader control block is zeroed, so the ordinary power-on path runs
our system with no BCB involved and `recovery` is the fallback. Android no
longer boots — its ramdisk is gone — which also retires the
`install-recovery.sh` trap for good. The stock `boot.img` is backed up in the
archive beside every other partition.

| Partition | Parameter LBA (`rkdeveloptool`) | Raw device LBA (`/dev/mmcblk1`) |
| --- | --- | --- |
| boot | 131072 | 139264 |
| recovery | 196608 | 204800 |
| BCB (`misc` + 16 KB) | 24608 | 32800 |

The BCB can be written from inside the running system, which is the cheap way to
reach the other image: `dd` `boot-recovery` to raw sector 32800 and reboot, then
zero those 8 sectors to come back. Both images carry the same build id today, so
nothing distinguishes them once booted; give the rescue one its own id when that
matters.

## Two images, and how to get a console

`boot` carries the appliance and `recovery` the rescue variant. They come from
one build: `tools/make-rescue-ramdisk.sh` appends a two-file archive
(`/etc/taq102-no-autostart`, `/etc/taq102-variant`) to the **uncompressed**
`rootfs.cpio` and compresses the pair once. Appending a second gzip *stream* to
a finished `rootfs.cpio.gz` does not work on this 4.4 kernel — it unpacks the
first member and ignores the rest, which looks exactly like the files never
having been added.

`/init` raises the backlight to `max_brightness` before anything draws: the
device tree default is 128 of 255, and a half-lit panel reads as bad colour
rather than as half brightness. Then inittab's `::once:` runs
`/usr/bin/taq102-app`, which prefers the installed desk launcher and otherwise starts `glcube`; each
application has five attempts, with desk exhaustion falling back to the cube.

Three ways to keep the screen for yourself: the rescue image, holding **Vol−**
while it boots (`adc-keys` reports `KEY_VOLUMEDOWN` and `KEY_BACK` on `event2`;
this board has no `KEY_VOLUMEUP`), or `killall glcube` from the serial console,
which is always there either way.

## Persistent storage, and why not by partition number

Everything in this image lives in RAM and dies at reboot. The last partition —
Android's `userdata`, 55 GB at LBA 4867072 — is where anything durable goes, and
`/init` mounts it at `/data` **only if it already carries ext4**; creating the
filesystem is a deliberate `mkfs.ext4`, never something a boot does. The kernel
has `CONFIG_EXT4_FS=y` already, so only `e2fsprogs` had to be added.

It finds that partition by **start sector**, not by number, and the reason is
sharper than the Android-versus-us mismatch already on record: the same kernel
and the same image listed **17 partitions starting at LBA 8192 on one boot and
16 starting at 16384 on the next**, so `userdata` was `p17` once and `p16`
immediately after. A partition number is not a stable name on this device.

## The two buttons

There are exactly two: power, and one other. The device tree declares two ADC
keys — "Volume Up" at 0 V reporting `KEY_BACK` (158) and "Volume Down" at 1.65 V
reporting `KEY_VOLUMEDOWN` (114) — and one of them does not exist in the
plastic, so `taq102-app` accepts either code for its skip-autostart hatch.

Holding that button at power-on makes stock U-Boot boot `recovery`, which is our
rescue image. U-Boot also has a `fastboot key pressed.` path next to
`recovery key pressed.` that would reach its `rkusb` gadget — loader mode
without a host — but with only one non-power button there is nothing to press
for it. The way into loader mode is therefore: button → rescue image →
`reboot-loader`.

## Android is gone

2026-09-02, after verifying all eleven partition backups byte-for-byte against
`SHA256SUMS.txt`:

- `userdata` (55 GB, LBA 4867072) carries `mkfs.ext4 -F -m 0 -L taq102-data` and
  mounts at `/data`. 54.1 GB free, and a file written before a reboot reads back
  after two.
- The first 1 MB of `cache`, `system`, `metadata`, `vendor` and `oem` is zeroed,
  so nothing can mount or resurrect them.
- Untouched, because the boot chain and the recovery path live there:
  `idbloader`, `uboot`, `trust`, `misc`, `resource`, `kernel`, `boot`,
  `recovery`, `backup`, `security`, `frp`.

Restoring Android means writing `partitions/*.img` back from the host in loader
mode. There is no path back through the device itself, which is the point.

## Wi-Fi

The RTL8723CS works, on the stock kernel, with the vendor's own module:
`blobs/8723cs.ko` straight off this device. That is the payoff for not
rebuilding the kernel — `CONFIG_MODVERSIONS=y` means a rebuilt kernel must
reproduce the vermagic *and* every symbol CRC, while under the stock kernel both
match by construction. `cfg80211` and `mac80211` are already built in.

`/usr/sbin/taq102-wifi up` loads it, pins the MAC, associates and runs `udhcpc`;
inittab does that before starting the application. Measured: association to a
WPA2 network, `192.168.1.77`, 20 ms to 1.1.1.1, HTTP fetch, and reachable from
another machine on the LAN.

Two things live on `/data`, since nothing else survives a reboot:

    /data/wifi.conf   what `wpa_passphrase <ssid> <psk>` writes
    /data/wifi.mac    the MAC to keep

The MAC file is not a nicety. `rk_vendor_read` fails on this board — there is no
MAC in vendor storage — so the driver assigns a **random one on every boot**, and
without pinning it the tablet appears as a new device and takes a new DHCP lease
each time. The script saves the first one it is given and sets it thereafter.

**A local package does not reinstall itself.** Editing
`package/taq102-wifi/taq102-wifi` and running `make` changed nothing on the
target: the package's stamp was already there, so the install step never re-ran,
and the tablet kept the old script while the build looked clean. Use
`make taq102-wifi-reinstall` after editing a file a package installs from its
own directory. For a package that compiles sources (`glcube`, `rescue-screen`,
`particles`), `make <pkg>-rebuild` does not re-sync the source either; only
`make <pkg>-dirclean` followed by `make <pkg>` does. And the mount the VM
reads the tree through has served stale and truncated files: run
`tools/vm-hash-check.sh` before a build that matters.

## The gestures, and the four ways they were wrong

`glcube` rotates with one finger, and with two it zooms, drags and twists at
once. Getting there took four bugs, and every one of them was the same mistake:
trusting a piece of state that was not mine to assume.

- **The current slot at open.** `ABS_MT_SLOT` is stream state, emitted only when
  it changes, so a reader that opens the device mid-stream does not know which
  contact the next position belongs to. Assuming zero parked a phantom finger in
  slot 0 that never lifted — this driver never selects slot 0, so it never sends
  that slot a tracking id of −1 — and every pinch measured against a frozen
  point. `EVIOCGMTSLOTS` asks the kernel for the truth at open; before the first
  slot event arrives, positions are dropped rather than guessed.
- **What makes a slot active.** A tracking id does, and nothing else. Treating a
  position as evidence of a finger is what made the phantom stick.
- **The pinch anchor across a dropout.** This controller drops a contact for a
  frame or two mid-gesture — measured: the trace goes 2 slots, 1, 2, with both
  fingers still down. Ending the pinch on the first lone frame meant re-anchoring
  on the next at a new separation, and the cube jumped. A pinch now survives four
  such frames, and will not anchor on contacts less than 40 px apart, which are
  one finger being split in two.
- **Filter state on a reused slot.** The 1€ filter keeps position and velocity
  per slot; slots get reused. Without a reset per contact, a new finger starts
  where the *previous* one in that slot ended and slides to where it really is
  over the tenth of a second the adaptive cutoff needs to notice the jump — so
  closing two fingers read as separating, and the cube grew while being pinched
  smaller.

Clamping the zoom also has to re-anchor, or holding against the limit integrates
a zoom that cannot happen and the fingers must give all of it back before
anything moves.

The rotation itself is a **trackball** (Shoemake's ARCBALL, Graphics Gems IV
1992, with Holroyd's hyperbolic sheet outside the sphere) in `src/arcball.c`: a
drag rolls a sphere behind the screen, and the rotation is the great-circle arc
between where the finger was and where it is. There is no gain constant to tune,
the grabbed point stays under the finger at any speed, and dragging near the rim
twists rather than tumbles. Orientation is a quaternion, so there is no gimbal
lock and momentum keeps the axis of the spin while bleeding off its angle.

`src/oneeuro.c` is the 1€ filter (Casiez, Roussel and Vogel, CHI 2012) on each
contact's coordinates: heavy smoothing when a finger is nearly still, where
jitter shows and lag does not, and none when it moves, where lag shows and
jitter does not. A plain low-pass would trade the jitter for lag, which is worse.

Two fingers give three independent measurements and each drives exactly one
thing — separation is zoom, midpoint is the drag, the angle of the line between
them is the twist — which is what lets one movement do all three. The twist is
unwrapped across ±π, or one `atan2` crossing would spin the cube half a turn in
a frame.

`GLCUBE_TRACE=1` makes it print the slots it sees, their filtered positions, the
camera distance and the pinch anchor once a second. Every bug above was found
with that and a capture from `evtest`, not by guessing.

## SSH

`taq102-ssh` starts dropbear with everything that must outlive a reflash on
`/data`:

    /data/ssh/host_rsa, /data/ssh/host_ed25519   this machine's identity
    /data/ssh/authorized_keys                    who may log in

Host keys in `/etc` would be regenerated every boot, since the root filesystem
is an initramfs, and every login would then be a changed-host-key warning that
was right. Password authentication is off (`-s -g`): root has no password on
this image, and giving one to a device on the LAN is worse than requiring a key.

    ssh -i ~/.ssh/taq102 root@<address>

Loader mode is now reachable over the network too — `reboot-loader` over SSH,
then `rkdeveloptool` — so a reflash needs neither the serial cable nor Android.

## The Wi-Fi does not always come up

Measured on 2026-09-02, on a boot no different from the ones that work:

    RTW: ERROR sdio_deinit: sdio_disable_func(-5)
    rtl8723cs: probe of mmc2:0001:1 failed with error -110

The vendor driver loses a race with its own power-up sequence, unbinds itself,
and there is no `wlan0`. `taq102-wifi` retries once through the BSP's
`/sys/class/rkwifi` power and card-detect nodes, which costs nothing to attempt.

**What does not work is worth more than what does.** Once the chip has failed
this way, reloading the module does not recover it, the full BSP power sequence
does not recover it, and a warm reboot does not either — none of them takes
power off the RTL8723CS. Only a real power-off does. Trying harder in software
made it worse: after several reload attempts the SDIO card stopped being
detected at all. The script now says so on `/dev/kmsg` rather than failing
silently.

## Status

This section is the state on 2026-09-02, kept because the sections that follow
build on it. The current state is at the end of this file ("The shimmer was
the PHY's own PLL") and in `TODO.md`: the appliance runs on our own 4.4.167
kernel from `boot`, `recovery` holds a stock-kernel rescue, and the panel is
steady at the vendor's PHY PLL.

On 2026-09-02 the tablet booted this image under the stock kernel, drove the
panel through DRM, read multitouch, and rendered with the GPU. `particles` is
the CPU application, `glcube` the GPU one; `glcube` spins with one finger and
zooms with two, tracking multitouch slots directly from the GSL3673's
protocol-B event stream.


## Repository layout

    br2-external/       Buildroot external tree: packages, defconfigs, rootfs overlays
    src/                the appliance and the control centre, in C; the files it
                        shares with the desk are copies from spectalive/dmxdesk,
                        listed with their tag in src/dmxdesk-shared.txt
    tests/              host tests; run with tools/test-control-centre-host.sh
    tools/              build, flash, kernel and diagnostic scripts
    kernel/             device tree, vendor 4.4.167 patches, mainline patches
    blobs/              vendor binaries, not redistributed; see blobs/README.md
    docs/journal.md     what was measured and why, in the order it was learned
    docs/evidence/      logs, captures and photographs behind the claims
    docs/research/      the route findings that set the direction

## Tests

The host suite runs with AddressSanitizer and UndefinedBehaviorSanitizer; the
boot test drives the launchers with local fakes:

```sh
tools/test-control-centre-host.sh  # needs stb_truetype.h; STB_DIR to point at it
python3 tests/boot/desk_boot_test.py
python3 tests/boot/logcap_test.py
python3 tests/diag/panel_trap_kmsg_test.py
```

The desk's own tests live with it, in spectalive/dmxdesk.

## Upstream

Two patches written for this device are applied to `rtw-next`, the rtw88
maintainer branch that feeds wireless-next. They fix an RTL8723CS that came
back from a warm reboot with the WLAN MAC unpowered while the SDIO function
still enumerated: the card-disable to card-emulation transition never withdrew
the SDIO suspend request on local register 0x86.

    43f6347e8bbe  wifi: rtw88: 8703b: complete the card-disable to card-emulation transition
    73e3b1c94c7d  wifi: rtw88: 8703b: stop the PCIe DMA write reaching SDIO

Both carry `Acked-by: Ping-Ke Shih <pkshih@realtek.com>`. The review thread is
at
<https://lore.kernel.org/linux-wireless/178914109042.64584.1681714272474754544@cristiandeluxe.dev/>.
They are in the maintainer's tree, not yet in Linus's.

## Firmware and vendor blobs

This repository redistributes no vendor binaries. The Realtek driver taken from
the stock Android system and the Silead touchscreen firmware are both extracted
from a device you own; `blobs/README.md` says how, and what each one has to
match. The build reads them from paths that `.gitignore` covers, so a checkout
is complete for everything except those files.

## Licence

GPL-2.0-or-later, in `LICENSE`. The repository carries kernel patches and
device trees derived from Linux, so the whole tree is distributed on those
terms.
