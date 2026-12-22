
import pandas as pd
from pathlib import Path

# Project directory
BASE_DIR = Path(__file__).resolve().parents[2]

# Dataset location
RAW_DATA_DIR = BASE_DIR / "data" / "raw"

# Output location
OUTPUT_DIR = BASE_DIR / "outputs"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)


def inspect_csv(file_path):

    print("\n" + "=" * 60)
    print("FILE:", file_path.name)
    print("=" * 60)

    try:
        # Read a small sample to inspect columns and data types
        sample = pd.read_csv(file_path, nrows=1000)

        print("\nColumn names:")
        print(sample.columns.tolist())

        print("\nData types:")
        print(sample.dtypes)

        print("\nFirst five records:")
        print(sample.head())

        # Process large CSV files in chunks
        total_rows = 0
        missing_values = pd.Series(dtype="int64")

        for chunk in pd.read_csv(file_path, chunksize=100000):

            total_rows += len(chunk)

            chunk_missing = chunk.isnull().sum()

            missing_values = (
                missing_values.add(
                    chunk_missing,
                    fill_value=0
                )
            )

        print("\nTotal rows:", total_rows)

        print("\nMissing values:")
        print(missing_values)

        return {
            "file_name": file_path.name,
            "total_rows": total_rows,
            "total_columns": len(sample.columns),
            "columns": ", ".join(sample.columns)
        }, missing_values

    except Exception as error:
        print("Error reading file:", error)
        return None, None


def main():

    csv_files = list(RAW_DATA_DIR.glob("*.csv"))

    if not csv_files:
        print("No CSV files found in data/raw/")
        print("Please extract the dataset into the raw folder.")
        return

    print("Total CSV files:", len(csv_files))

    inventory = []
    missing_report = []

    for file_path in csv_files:

        result, missing = inspect_csv(file_path)

        if result is not None:
            inventory.append(result)

            for column, count in missing.items():
                missing_report.append({
                    "file_name": file_path.name,
                    "column": column,
                    "missing_count": int(count)
                })

    # Save dataset inventory
    pd.DataFrame(inventory).to_csv(
        OUTPUT_DIR / "dataset_inventory.csv",
        index=False
    )

    # Save missing-value report
    pd.DataFrame(missing_report).to_csv(
        OUTPUT_DIR / "missing_values.csv",
        index=False
    )

    print("\nDataset inspection completed!")
    print("Reports saved inside outputs/")


if __name__ == "__main__":
    main()
