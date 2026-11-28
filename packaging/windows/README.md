# Audio Splitter – Wydanie Portable dla Windows 11 (x64)

## Uruchamianie aplikacji (dla użytkownika)

1. Rozpakuj całe archiwum **ZIP** do wybranego folderu (np. na Pulpicie lub w Dokumentach). Nie uruchamiaj programu bezpośrednio z wnętrza nierozpakowanego archiwum ZIP.
2. Otwórz rozpakowany folder `AudioSplitter` i uruchom plik **`AudioSplitter.exe`**.
3. Wybierz nagranie `.mp3` lub `.m4a` (przyciskiem **„Wybierz plik…”** albo przeciągając plik na okno programu).
4. Ustaw docelową długość części w formacie **`MM:SS`** (domyślnie `30:00`, zakres od `01:00` do `60:00`), sprawdź folder docelowy oraz separator nazwy (domyślnie `_part_`, może być pusty).
5. Kliknij **„Podziel nagranie”**.

### Logi diagnostyczne

Pliki dziennika diagnostycznego są zapisywane automatycznie w katalogu użytkownika:
`%LOCALAPPDATA%\AudioSplitter\logs\app.log` (rotacja `5 MB × 3 pliki`).

---

## Samodzielne budowanie paczki Portable ZIP ze źródeł

W podkatalogu `source/` tej dystrybucji znajduje się kompletny kod źródłowy aplikacji (zgodnie z licencją GNU GPL v3.0).

1. Przygotuj środowisko **Python 3.15.2 (64-bit)** na Windows 11.
2. Umieść pliki `ffmpeg.exe` oraz `ffprobe.exe` (kompilacja `gyan.dev` GPLv3) w `tools\ffmpeg\windows-x64\` (lub w `C:\ffmpeg\bin`).
3. W katalogu głównym źródeł wykonaj:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\python.exe packaging\generate_icon.py
.\.venv\Scripts\python.exe packaging\build_portable.py
```

Wynikowe archiwum ZIP zostanie utworzone w folderze `dist\`.

## Informacje licencyjne

- Program **Audio Splitter** jest wolnym oprogramowaniem wydanym na warunkach licencji **GNU General Public License v3.0** (`LICENSE`).
- Noty licencyjne dotyczące dołączonych komponentów **FFmpeg** (GPLv3) oraz **PySide6 / Qt** (LGPLv3 / GPLv3) znajdują się w katalogu `LICENSES\`.
