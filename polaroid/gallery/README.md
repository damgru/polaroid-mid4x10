# Zrzuty z Androida 17 na ARMv7

Zrzuty interfejsu pochodzą z QEMU na czterech wirtualnych rdzeniach ARMv7 z 1 GB RAM.
Pliki `network.png`, `wifi.png`, `lock-wifi.png` i `peer-*.png` pokazują
wirtualny ekran VKMS. Pozostałe
zrzuty interfejsu pochodzą z kontrolera RK3126 z panelem LVDS. Oba warianty mają
rozdzielczość 1024×600.
PNG zawierają pełny obraz bez ramek i retuszu. Czas na pasku stanu
pochodzi z zegara maszyny wirtualnej.

## Konfiguracja Camera2 w Androidzie

`camera2-configure.png` przedstawia konfigurację sesji podglądu przed
wyświetleniem pierwszej klatki. W tym uruchomieniu aplikacja sprawdziła
12 obrazów YUV. PixelCopy potwierdził dwa wzory w oknie aplikacji.
Odczyt całego ekranu LVDS zakończył się wcześniej, na etapie konfiguracji.

## Pięć sesji w jednym rozruchu

`camera2-repeat.png` pokazuje podgląd po optymalizacji przeliczania wzoru
testowego na RGB. Liczba 8 na pasku to minimum wymagane przez test.
Aplikacja sprawdziła 45 klatek w trybie REPEAT. W ostatniej sesji
odebrała 33 klatki i porównała dwa wzory w oknie za pomocą PixelCopy.
Odczyt ekranu LVDS pokazał podgląd REPEAT, a następnie ekran startowy
kolejnego procesu. Liczby klatek pochodzą z logu aplikacji.

## Powrót obrazu po błędzie podglądu

W powtórce z pulą ośmiu buforów w QEMU po serii YUV i zdjęciu JPEG trzecia sesja
zakończyła się błędem `preview backlog` (`camera2-backlog.png`).
Po ponownym otwarciu aparatu w czwartej sesji aplikacja odebrała
460 800 bajtów YUV oraz 35 905 bajtów JPEG z tym samym znacznikiem
czasu. Panel pokazał obraz z etykietą `STILL quality=90`
(`camera2-reopen.png`). Ekran odświeżał się z opóźnieniem względem
logów. W zapisie czwartej sesji znalazło się też osiem spóźnionych
wyników poprzedniego procesu. Weryfikator odrzucił tę sesję. Piąta
ponownie przepełniła kolejkę. Oba zrzuty pochodzą z wersji sprzed
zmiany sposobu przechowywania powtarzalnych klatek.

## Podgląd aparatu na VKMS

`camera-preview.png` pochodzi z [osobnej próby ARMv7](../kernel/README.md#camera-preview-through-vkms-writeback)
z jednym rdzeniem i 512 MiB RAM. Program korzysta z bibliotek Androida 17
i sterownika V4L2. Pokazuje cztery klatki z symulowanego wejścia CIF.
Po potwierdzeniu wyświetlenia ostatniej klatki odczytuje z VKMS cały
ekran 1024×600. W galerii jest wynik tego odczytu bez kadrowania.
Wzór 640×480 służy do sprawdzania kolejności kanałów i położenia pikseli.
Próba nie uruchamia Camera2 ani pulpitu.

## Jak odświeżać galerię

Po zmianie widocznej funkcji powtórz próbę i odśwież odpowiadający jej
zrzut w [głównym README](../../README.md). Zachowaj nazwy plików dla
tych samych ekranów. Dodaj nowy ekran po jego rzeczywistym uruchomieniu.
Rozdziel zrzuty z QEMU i z tabletu. W podpisach podaj aplikację oraz
zakres próby. Pojedyncza klatka nie dowodzi płynności, działania dźwięku
ani zakończenia całego testu.

### RK3126 i WIN0

Do przechwytywania użyj czystej maszyny testowej bez kont i prywatnych
danych. W osobnym katalogu z prawami 0700 utwórz lokalne gniazdo QMP,
dodając do polecenia startowego QEMU opcję
`-qmp "unix:$PRIVATE/state,server=on,wait=off"`. Gniazda używaj tylko
lokalnie. Obserwacja przez QMP może zmienić czas wykonania próby.

Z katalogu głównego projektu wykonaj poniższe polecenia, gdy ekran jest
widoczny. Katalog roboczy `$PRIVATE` musi znajdować się poza repozytorium.

```sh
PYTHONPATH=polaroid python3 -B -m unittest test_capture_win0 test_vop_sample
python3 -B polaroid/capture_win0.py "$PRIVATE/state" "$PRIVATE/frame.png"
```

Narzędzie obsługuje model WIN0 z tego projektu i pamięć 1 GB od
0x60000000. Odczytuje tablice IOMMU oraz wiersze bufora obrazu. Sprawdza
dwa odczyty pikseli i mapowanie stron. Odrzuca jednolity obraz, zmianę
bufora i dodatkową warstwę WIN1. W tych przypadkach poczekaj na stabilną
klatkę. Przy braku obrazu sprawdź w logu podłączenie LVDS-1 przez
drm_hwcomposer. Sam stan włączenia wyświetlacza w Androidzie nie wystarcza.

Przed skopiowaniem PNG do tego katalogu sprawdź pełny obraz i odpowiadający
mu etap w logu. Pomiń klatki z danymi użytkownika, identyfikatorami lub
powiadomieniami prywatnymi. Pliki robocze, logi i obrazy dysków pozostają
poza repozytorium.

Po dodaniu zrzutów uruchom z katalogu głównego projektu
`PYTHONPATH=polaroid python3 -B -m unittest test_gallery`. Test sprawdza
odnośniki do pełnych obrazów, rozmiar i format klatek, sumy kontrolne,
powtórzone obrazy oraz brak dodatkowych bloków metadanych PNG. Treść
widoczną na ekranie trzeba nadal sprawdzić ręcznie.

## Ustawienia i ekran

Po wybudzeniu Launcher3 w maszynie testowej uruchom w jej konsoli
pierwsze polecenie. Poczekaj na `Status: ok` i widoczną listę kategorii.
Przechwyć `settings.png`. Następnie wykonaj drugie polecenie i po
wyświetleniu opcji jasności przechwyć `display.png`.

```sh
cmd activity start -W --user 0 -a android.settings.SETTINGS
cmd activity start -W --user 0 -a android.settings.DISPLAY_SETTINGS
```

Android może potwierdzić start aktywności, gdy widać jeszcze pustą
powierzchnię okna. Oba zrzuty pokazują interfejs. Próba nie obejmuje
obsługi dotyku ani zmiany ustawień.

## Bateria i wybudzanie

Użyj dwóch osobnych migawek QEMU z wirtualnym AXP192 zgodnie z opisem
[próby LVDS](../README.md#board-monitor-on-the-lvds-desktop).
Wybierz kolejno `--dw-pmic-state charge` i `--dw-pmic-state discharge`.
Po uruchomieniu ActivityManagera włącz procent na pasku w konsoli gościa.

```sh
settings put system status_bar_show_battery_percent 1
dumpsys -t 45 battery
```

W próbie bez zasilacza ekran blokady wygasił się jeszcze podczas rozruchu.
Na czas obserwacji w jednorazowej maszynie użyj poniższych poleceń.
Zapisz `battery-lock.png`, gdy widać zegar, tapetę i ikonę 56%.

```sh
cmd power set-wakelock acquire SCREEN_BRIGHT_WAKE_LOCK
input keyevent WAKEUP
```

W powtórce z opcją `--dw-pmic-state discharge` skrypt testowy sam
podtrzymuje wyświetlacz do chwili sprawdzenia pulpitu. W tym wariancie
pomiń ręczne włączanie blokady i sprawdź komunikat
`MID4X10-screen-released` przed otwarciem Ustawień.

Po przejściu do pulpitu otwórz widok baterii. Zapisz `settings-start.png`
podczas wyświetlania ikony koła zębatego przy 56% baterii.
Poczekaj na załadowanie opisu pod paskiem. Dla `battery-charge.png`
sprawdź napis „Charging”, 97% i zieloną ikonę z błyskawicą.
Dla `battery-discharge.png` sprawdź „Not charging”, 56% w Ustawieniach
i ikonę bez błyskawicy. Sam wynik `Status: ok` nie potwierdza, że
okno jest widoczne nad ekranem blokady.

```sh
cmd activity start -W --user 0 -a android.intent.action.POWER_USAGE_SUMMARY
dumpsys -t 45 battery
```

Jeśli blokada wygaszania była włączana ręcznie, zwolnij ją poleceniem
`cmd power set-wakelock release SCREEN_BRIGHT_WAKE_LOCK`.
Porównaj każdy zrzut z raportem BatteryService. Nie wymuszaj odczytów
przez `cmd battery set`. Poziom zależy od napięcia na wirtualnej magistrali.

## Instalacja aplikacji z dwóch APK

Wykonaj [próbę instalacji ARMv7](../README.md#armv7-split-apk-on-android-17-in-qemu)
w jednorazowej maszynie. Do zrzutu pulpitu z pokazanym procentem baterii
włącz w jej konsoli `settings put system status_bar_show_battery_percent 1`.
Przed instalacją poczekaj na zegar, ikony i wyszukiwarkę Launcher3.

Zapisz `split-apk.png` po wyświetleniu nazwy pakietu ABI i zielonego
wyniku JNI. Zaczekaj na `MID4X10-split-pass` i sprawdź log narzędziem
`check_split_probe.py`. Dopiero wtedy otwórz szczegóły aplikacji w QEMU.

```sh
cmd activity start -W --user 0 -a android.settings.APPLICATION_DETAILS_SETTINGS -d package:org.mid4x10.splitprobe
```

Przed zapisaniem `split-info.png` sprawdź nazwę aplikacji i widoczność
opcji na ekranie. Android może zgłosić `Status: ok` przed wyświetleniem
treści. Test dotyczy naszej aplikacji. Zrzuty Chrome i YouTube wymagają
uruchomienia każdego z tych programów osobno.

## Zapis i odczyt PNG w Pobranych

W jednorazowym Androidzie 17 uruchom [test usuwania folderów](../README.md#downloads-directory-removal-in-the-android-17-vm).
Po obu rundach i wyniku `MID4X10-rmdir-pass` uruchom [test MediaStore](../README.md#android-storage-accounting-and-scoped-downloads).
Po etapie `publish` zapisz `download-probe.png`, gdy pod odczytanym
obrazem gór widać wynik porównania 57 600 pikseli. Otwórz Pliki akcją
`android.intent.action.VIEW_DOWNLOADS` i zaczekaj na miniaturę.
Porównaj widok bez filtra z listą plików i wynikami zapytania do
MediaStore bez wywoływania skanowania. Zapisz `downloads-clean.png`.
`downloads-stale.png` dokumentuje ten sam widok przed poprawką w osobnej
maszynie. Widać na nim cztery wpisy po usuniętych katalogach testowych.

Zrzut `downloads.png` z filtrem Images pochodzi z wcześniejszej próby.
Żeby go powtórzyć, na ekranie 1024×600 wybierz filtr poleceniem
`input tap 75 142`. Wyłącz filtr przed dalszym porównaniem.

Po etapie `remove` zapisz `download-deleted.png` z napisem „Reopened
and deleted”. Widoczny obraz pozostaje w pamięci aplikacji. Sprawdź
log narzędziem `check_download_probe.py`. Ponownie otwórz Pobrane
i zaczekaj na „No items” przed zapisaniem `downloads-empty.png`.
Sama biała lista może oznaczać, że trwa wczytywanie. Plik powstał
lokalnie. Próba nie obejmuje pobierania danych z internetu.

## Ustawienia sieci na VKMS

Uruchom [izolowaną próbę WPA2](../ram/wifi_guest/peer.md#wpa2-personal) na świeżej
kopii systemu z `--hwsim-long-probe` i poprawką IDLETIMER. Po potwierdzeniu
odpowiedzi IPv6 w usłudze testowej odblokuj ekran poleceniem
`wm dismiss-keyguard`. W systemie gościa otwórz kolejno obie aktywności,
czekając na pełne wyświetlenie każdej z nich.

```sh
cmd activity start -W --user 0 -a android.settings.WIRELESS_SETTINGS -p com.android.settings
cmd activity start -W --user 0 -a android.settings.WIFI_SETTINGS -p com.android.settings
```

Na hoście użyj własnego procesu QEMU z jednorazową pamięcią memfd.
Podaj dokładny plik guest.raw z argumentu dysku sys i System.map z tej
samej kompilacji. Narzędzie otwiera pamięć tylko do odczytu. Nie zapisuje
jej kopii. Używaj go wyłącznie w maszynie bez kont i prywatnych danych.

```sh
PYTHONPATH=polaroid python3 -B -m unittest test_capture_vkms test_gallery
python3 -B polaroid/capture_vkms.py "$PID" "$DISK" "$BUILD/System.map" "$PRIVATE/frame.png"
```

Układ struktur odpowiada kompilacji 7.3.9 dla ARM bez LPAE. Po zmianie
jądra sprawdź przesunięcia pól DRM i VKMS przez `offsetof` w tej samej
konfiguracji. Narzędzie sprawdza tablice stron, format ABGR8888 lub
XBGR8888 i dwa odczyty klatki. Obejrzyj pełny obraz przed publikacją.
Na wolnym emulatorze nawet dwa identyczne odczyty mogą pokazać połowę
przejścia między ekranami. W razie potrzeby powtórz odczyt.

Podczas próby host odebrał potwierdzenie wymiany HTTP z drugiej stacji.
Android następnie zgłosił utratę ramek beacon i rozłączenie z kodem 4.
Na obu zrzutach widać stan po rozłączeniu. `midlab` to wyłącznie nazwa
sieci laboratoryjnej. Znak zapytania przy baterii pochodzi z maszyny bez
symulacji układu zasilania.

Kadr `lock-wifi.png` pokazuje [próbę wideo](../ram/wifi_guest/peer.md#isolating-screen-state-transport-and-playback) przed rozłączeniem. Sieć midlab z założenia nie ma wyjścia do internetu. Powiadomienie nie oznacza utraty połączenia z lokalnym serwerem.

### WebView przez WPA2 na VKMS

Klatki `peer-home.png`, `peer-first.png` i `peer-last.png` pochodzą z jednego
rozruchu Androida z opcją `--hwsim-slow-guest`. Odtwarzacz czekał na potwierdzenie adresu interfejsu Wi-Fi.
Po wyświetleniu pulpitu aplikacja sprawdziła nagłówek WebM, a WebView
pobrał film z drugiej maszyny ARM przez WPA2. Czerwone pole przesunęło
się z lewego górnego rogu do prawego dolnego. Odczyty okna aplikacji
i zapis serwera potwierdziły wynik niezależnie od zrzutów VKMS.
Android zgłosił aktywne odtwarzanie i dekodowanie Opus. Próba nie mierzy
sygnału na głośniku ani płynności filmu na tablecie.
[Opis próby](../ram/wifi_guest/peer.md#network-video-and-audio-memory).

### Systemowy wybór zdjęć

Kadr `photo-picker.png` pochodzi z WIN0 po zakończeniu rozruchu Androida 17
z równoległym otwieraniem baz MediaProvider. W prywatnej konsoli QEMU
uruchomiono `am start -W -a android.provider.action.PICK_IMAGES -t 'image/*'`.
Android zwrócił `Status: ok` i zgłosił aktywne okno PhotoPickerActivity.
Czas uruchomienia zgłoszony przez Androida wyniósł 42,261 s. Obraz na
panelu zmienił się później. Ostatnie cztery klatki były identyczne.
Lista jest pusta.

Kadr `picker-reader.png` pochodzi z [próby z dwiema aplikacjami](../README.md#cross-app-android-17-photo-picker-check)
w innym uruchomieniu. Pierwsza zapisała i ponownie odczytała obraz.
Druga wyświetliła „Waiting for photo selection” przed pojawieniem się
systemowego selektora na panelu.

Kadry `photo-picker-grid.png` i `photo-grant.png` pochodzą z jednego
kolejnego uruchomienia Androida 17 ARMv7 w QEMU. Panel WIN0 pokazał
miniaturę w sekcji Recent. Po dotknięciu miniatury druga aplikacja
wyświetliła obraz testowy i potwierdziła odczyt 57 600 pikseli bez prawa
zapisu. Skrypt potwierdził wynik w aktywnym procesie czytnika.
Obraz wygenerowała pierwsza aplikacja. Test nie korzystał z aparatu.
