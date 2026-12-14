"""Воспроизводимая аналитическая панель WDI из зарегистрированного raw-снимка.

Запуск: python -m src.etl.build
Raw-файлы не изменяются; результат пересобирается в data/interim/.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from src.etl.download import ROOT
from src.etl.wdi import load_wdi, to_wide

OUT = ROOT / "data" / "interim" / "wdi_panel.parquet"


def build_panel() -> pd.DataFrame:
    """Одна строка на страну-год; явные исправления и флаги качества."""
    panel = to_wide(load_wdi())
    panel["gdi_raw"] = panel["gdi"]

    # В ETH одиннадцать последовательных точных нулей до первого ненулевого
    # наблюдения в 2011 году. Статистика ООН показывает валовое накопление
    # основного капитала 20.3%, 23.0%, 22.4% ВВП в 2000, 2005, 2009 годах:
    # https://unstats.un.org/unsd/publications/pocketbook/files/world-stats-pocketbook-2010.pdf
    # Это не тот же показатель (без изменения запасов), но сильное независимое
    # свидетельство против реального нуля общей валовой аккумуляции.
    eth_zero = (
        panel["iso3"].eq("ETH")
        & panel["year"].between(2000, 2010)
        & panel["gdi"].eq(0)
    )
    if eth_zero.sum() != 11:
        raise ValueError(f"Ожидалось 11 нулей ETH GDI, найдено {eth_zero.sum()}")
    panel["gdi_eth_zero_to_nan"] = eth_zero
    panel.loc[eth_zero, "gdi"] = np.nan

    # Подозрительные ряды сохраняем: флаг позволяет исключать их в робастности.
    panel["gdi_dji_review"] = panel["iso3"].eq("DJI") & panel["gdi"].notna()
    panel["rents_coal_cpv_review"] = panel["iso3"].eq("CPV") & panel["rents_coal"].notna()

    if (panel["gdp_pc"].dropna() <= 0).any():
        raise ValueError("Логарифм ВВП на душу требует положительных значений")
    panel["log_gdp_pc"] = np.log(panel["gdp_pc"])
    panel["rents_oil_mineral"] = panel[["rents_oil", "rents_mineral"]].sum(
        axis=1, min_count=2
    )
    return panel


if __name__ == "__main__":
    result = build_panel()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    result.to_parquet(OUT, index=False)
    print(f"{OUT}: {len(result)} строк, {len(result.columns)} столбцов")
    for column in ("gdi_eth_zero_to_nan", "gdi_dji_review", "rents_coal_cpv_review"):
        print(f"{column}: {result[column].sum()}")
