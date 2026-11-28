# Audio Splitter

Przenośna (portable) aplikacja desktopowa dla systemu **Windows 11 (64-bit)** służąca do szybkiego, bezstratnego dzielenia długich nagrań audio (`.mp3` oraz `.m4a` – np. wykładów, spotkań czy nagrań z dyktafonu w telefonie) na krótsze części o zadanej długości.

## Najważniejsze cechy

- **Brak utraty jakości:** dzielenie strumienia bez ponownego kodowania (`ffmpeg -c copy -f segment -segment_times ... -reset_timestamps 1`).
- **Bezpieczeństwo plików:** plik źródłowy jest wyłącznie do odczytu; istniejące pliki w folderze docelowym nigdy nie są nadpisywane (w razie kolizji cała seria otrzymuje spójną nazwę bazową `nazwa (1)`).
- **Reguła krótkiego ogona (`< 1 s`):** końcówka nagrania krótsza niż `1.0 s` pozostaje w przedostatniej części zamiast tworzyć ułamkowy plik.
- **Bezpieczne anulowanie i zamykanie:** praca na katalogu tymczasowym z listą zamkniętych segmentów (`-segment_list`) gwarantuje zachowanie ukończonych części i usunięcie niedokończonego pliku przy anulowaniu.
- **Pełna przenośność:** paczka ZIP zawiera plik `.exe`, biblioteki uruchomieniowe oraz binaria `ffmpeg.exe` i `ffprobe.exe`. Nie wymaga instalacji Pythona ani FFmpeg.

## Wymagania deweloperskie

- Windows 11 (x64)
- Python 3.15.2
- Binaria `ffmpeg.exe` oraz `ffprobe.exe` w `tools/ffmpeg/windows-x64/` (lub `C:\ffmpeg\bin`)

## Uruchamianie w trybie deweloperskim

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\python.exe -m audio_splitter
```

## Testy i jakość kodu

```powershell
.\.venv\Scripts\python.exe -m pytest -v
.\.venv\Scripts\python.exe -m ruff check src tests packaging
```

## Budowanie paczki portable ZIP

```powershell
.\.venv\Scripts\python.exe packaging\build_portable.py
```

Gotowe archiwum zostanie zapisane w katalogu `dist/AudioSplitter-0.1.0-windows-x64-portable.zip`.

## Licencja

Aplikacja jest udostępniana na licencji **GNU General Public License v3.0 (GPL-3.0)** – pełny tekst znajduje się w pliku `LICENSE`.
