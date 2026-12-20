"""Панель AidData GCDF 3.0. Запуск: python -m src.etl.aiddata.

Ноль означает отсутствие отобранных записей в AidData, а не доказанное
отсутствие кредитования. «Проектные» здесь означает кредиты без маркера
Rescue; это не отдельный отбор инфраструктурных проектов.
"""

from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import polars as pl

from src.etl.countries import AFRICA_ISO3, YEARS
from src.etl.download import RAW, ROOT, read_manifest, sha256

ARCHIVE = RAW / "AidDatas_Global_Chinese_Development_Finance_Dataset_Version_3_0.zip"
OUT_DIR = ROOT / "data" / "interim"

def load_aiddata(path: Path = ARCHIVE) -> pl.DataFrame:
    """Проверить SHA-256 и прочитать XLSX внутри ZIP без распаковки на диск."""
    path = Path(path)
    record = read_manifest().get(path.name)
    if record is None:
        raise ValueError(f"{path.name} не зарегистрирован в MANIFEST.md")
    if sha256(path) != record["sha256"]:
        raise ValueError(f"{path.name}: хеш не совпадает с манифестом")
    with ZipFile(path) as archive:
        books = [
            name for name in archive.namelist()
            if name.lower().endswith(".xlsx") and not name.startswith("__MACOSX/")
        ]
        if len(books) != 1:
            raise ValueError(f"Ожидалась одна книга XLSX, найдены: {books}")
        return pl.read_excel(
            BytesIO(archive.read(books[0])), sheet_name="GCDF_3.0", engine="calamine"
        )


def select_africa_loans(df: pl.DataFrame) -> pl.DataFrame:
    """Отобрать кредитные записи Африки, рекомендованные для агрегации."""
    return df.filter(
        (pl.col("Recommended For Aggregates") == "Yes")
        & (pl.col("Flow Type") == "Loan")
        & pl.col("Recipient ISO-3").is_in(list(AFRICA_ISO3))
    )


def count_loans_by_year(loans: pl.DataFrame, count_name: str) -> pl.DataFrame:
    """Посчитать кредитные записи по стране и году обязательства."""
    return (
        loans
        .group_by(["Recipient ISO-3", "Commitment Year"])
        .agg(pl.len().alias(count_name))
        .rename({
            "Recipient ISO-3": "iso3",
            "Commitment Year": "year",
        })
        .sort(["iso3", "year"])
    )


def summarize_amounts_by_year(loans: pl.DataFrame) -> pl.DataFrame:
    """Суммы известных обязательств и признаки их полноты."""
    amount = "Adjusted Amount (Constant USD 2021)"

    yearly = loans.group_by(
        ["Recipient ISO-3", "Commitment Year"]
    ).agg(
        pl.col(amount).sum().alias("known_amount_usd"),
        pl.col(amount).count().alias("known_amount_count"),
        pl.col(amount).null_count().alias("missing_amount_count"),
    )

    return (
        yearly
        .with_columns(
            pl.when(pl.col("known_amount_count") == 0)
            .then(None)
            .otherwise(pl.col("known_amount_usd"))
            .alias("known_amount_usd"),
            (pl.col("missing_amount_count") == 0).alias("amount_complete"),
        )
        .rename({
            "Recipient ISO-3": "iso3",
            "Commitment Year": "year",
        })
        .sort(["iso3", "year"])
    )


def build_aiddata_panel(
        df: pl.DataFrame,
        *,
        apply_corrections: bool = True,
) -> pl.DataFrame:
    """Собрать панель с возможностью отключить исправления."""
    if apply_corrections:
        df = apply_reviewed_corrections(df)

    loans = select_africa_loans(df)
    keys = ["iso3", "year"]
    for column in ("AidData Record ID", "Recipient ISO-3", "Commitment Year"):
        if loans[column].null_count():
            raise ValueError(f"Пропуски в ключевом поле {column}")
    if loans["AidData Record ID"].is_duplicated().any():
        raise ValueError("Повторяющиеся AidData Record ID")
    if loans.filter(~pl.col("Commitment Year").is_in(list(YEARS))).height:
        raise ValueError("Год обязательства вне периода панели")
    rescue_values = set(loans["Rescue"].drop_nulls().unique().to_list())
    if rescue_values - {"Yes"}:
        raise ValueError(f"Неожиданные значения Rescue: {rescue_values}")
    amount = loans["Adjusted Amount (Constant USD 2021)"].drop_nulls()
    if (amount < 0).any() or not amount.is_finite().all():
        raise ValueError("Отрицательные или не конечные скорректированные суммы")

    projects = loans.filter(pl.col("Rescue").is_null())
    grid = pl.DataFrame({"iso3": sorted(AFRICA_ISO3)}).join(
        pl.DataFrame({"year": list(YEARS)}), how="cross"
    )
    panel = (
        grid
        .join(count_loans_by_year(loans, "loan_count"), on=keys, how="left", validate="1:1")
        .join(count_loans_by_year(projects, "project_loan_count"), on=keys, how="left", validate="1:1")
        .join(summarize_amounts_by_year(projects), on=keys, how="left", validate="1:1")
        .with_columns(
            pl.col("loan_count", "project_loan_count").fill_null(0),
        )
        .with_columns(
            # Только отсутствие кредитных записей обосновывает нулевую сумму.
            # При наличии кредитов полностью неизвестная сумма остаётся null.
            pl.when(pl.col("project_loan_count") == 0)
            .then(0.0).otherwise(pl.col("known_amount_usd")).alias("known_amount_usd"),
            pl.col("known_amount_count", "missing_amount_count").fill_null(0),
        )
        .with_columns(
            (pl.col("missing_amount_count") == 0).alias("amount_complete"),
        )
        .sort(keys)
    )
    if panel.height != len(AFRICA_ISO3) * len(YEARS) or panel.select(keys).is_duplicated().any():
        raise ValueError("Нарушена полнота или уникальность сетки страна × год")
    if panel["loan_count"].sum() != loans.height or panel["project_loan_count"].sum() != projects.height:
        raise ValueError("Потеряны записи при агрегации")
    if panel.filter(
        (pl.col("known_amount_count") + pl.col("missing_amount_count") != pl.col("project_loan_count"))
        | (pl.col("project_loan_count") > pl.col("loan_count"))
    ).height:
        raise ValueError("Несогласованные счётчики кредитов")
    return panel


def apply_reviewed_corrections(df: pl.DataFrame) -> pl.DataFrame:
    """Применить документированные исправления для GCDF 3.0."""
    # 85217 и 91993 описывают один кредит AGTF.
    # Сохраняем 91993: соглашение подписано в 2019 году.
    # Основание и источники: notebooks/03_panel_analysis.ipynb.
    return df.filter(
        pl.col("AidData Record ID").is_null()
        | ~pl.col("AidData Record ID").is_in([85217])
    )


if __name__ == "__main__":
    raw = load_aiddata()
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    for name, corrections in [
        ("original", False),
        ("corrected", True),
    ]:
        panel = build_aiddata_panel(
            raw, apply_corrections=corrections
        )
        output = OUT_DIR / f"aiddata_panel_{name}.parquet"
        panel.write_parquet(output)

        print(
            output.name,
            panel.shape,
            "записей без Rescue:",
            panel["project_loan_count"].sum(),
        )