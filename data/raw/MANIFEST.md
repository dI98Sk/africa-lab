# Манифест сырых данных

Файлы в `data/raw/` неизменяемы: только читаем, правки — кодом в `src/etl/build.py`.
Строки добавляет `src/etl/download.py` автоматически.

| Датасет | Версия | Файл | URL | Скачано | SHA-256 |
|---|---|---|---|---|---|
| WDI | API v2, снимок 20261116 | wdi_snapshot_20261116.json | https://api.worldbank.org/v2 | 2026-11-16 | 4f2445681ccf11a88d6a52d08c1cd37a8343794da8808367bfd1c5a8b60cac9d |
| WDI | API v2, снимок 20261118 | wdi_snapshot_20261118.json | https://api.worldbank.org/v2 | 2026-11-18 | 6f1f0d722c829d4b0583835026059561e5facaa1379b8adb842e4e2150724bc0 |
| AidData GCDF | 3.0 | AidDatas_Global_Chinese_Development_Finance_Dataset_Version_3_0.zip | https://docs.aiddata.org/ad4/datasets/AidDatas_Global_Chinese_Development_Finance_Dataset_Version_3_0.zip | 2026-12-09 | 290da2887a6984beaa6d269d2171798951e0644cae579497dafb8bd78646e097 |
