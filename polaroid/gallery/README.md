# Zrzuty z Androida 17 na ARMv7

Wszystkie obrazy pochodzą z kontrolera wyświetlacza RK3126 w QEMU.
Maszyna ma cztery wirtualne rdzenie, 1 GB RAM i panel LVDS 1024×600.
PNG zawierają pełny obraz bez ramek i retuszu. Czas na pasku stanu
pochodzi z zegara maszyny wirtualnej.

## Jak odświeżać galerię

Po zmianie widocznej funkcji powtórz próbę i odśwież odpowiadający jej
zrzut w [głównym README](../../README.md). Zachowaj nazwy plików dla
tych samych ekranów. Dodaj nowy ekran po jego rzeczywistym uruchomieniu.
Rozdziel zrzuty z QEMU i z tabletu. W podpisach podaj aplikację oraz
zakres próby. Pojedyncza klatka nie dowodzi płynności, działania dźwięku
ani zakończenia całego testu.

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
