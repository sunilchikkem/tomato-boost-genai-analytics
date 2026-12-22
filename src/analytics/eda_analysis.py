
import pandas as pd
import matplotlib.pyplot as plt
import seaborn as sns
from pathlib import Path

# Project paths
BASE_DIR = Path(__file__).resolve().parents[2]
DATA_DIR = BASE_DIR / "data" / "processed"

# Find cleaned CSV files
csv_files = list(DATA_DIR.glob("*.csv"))

for file in csv_files:
    print("\nDataset:", file.name)

    df = pd.read_csv(file)

    # 1. Dataset dimensions
    print("Rows and columns:", df.shape)

    # 2. Column information
    print("\nColumn names:")
    print(df.columns.tolist())

    # 3. Data types
    print("\nData types:")
    print(df.dtypes)

    # 4. Statistical summary
    print("\nStatistical summary:")
    print(df.describe(include="all").T)

    # 5. Missing values
    print("\nMissing values:")
    print(df.isnull().sum())

    # 6. Duplicate records
    print("\nDuplicate records:", df.duplicated().sum())
