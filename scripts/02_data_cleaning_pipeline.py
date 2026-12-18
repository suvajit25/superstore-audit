#!/usr/bin/env python3
"""
02_data_cleaning_pipeline.py - Week 2 cleaning pipeline (Python track)

Applies the cleaning rules verified in 02_cleaning_validation.ipynb to the four
source datasets and writes cleaned tables, cleaning logs and anomaly logs.

Rules in one place
  * Raw files are only read, never changed.
  * Nothing is deleted silently: problems are flagged in new columns. The only rows
    removed are exact duplicates (Retail datasets) and the Olist geolocation table is
    aggregated to one row per ZIP prefix. Every removal is logged with counts.
  * Control totals are asserted after cleaning (rows and money).

Usage (for example in Colab, from the repository root):
    python scripts/02_data_cleaning_pipeline.py --raw-dir raw --out-dir cleaned
    python scripts/02_data_cleaning_pipeline.py --raw-dir raw --out-dir cleaned --only superstore olist

Expected raw files inside --raw-dir (searched recursively):
    Sample - Superstore.csv, Online Retail.xlsx, online_retail_II.xlsx,
    olist_*_dataset.csv (8 files) and product_category_name_translation.csv
"""
import argparse
import glob
import os
import re
import shutil
import sys

import numpy as np
import pandas as pd

# ----------------------------------------------------------------------------
# Constants (control totals come from the Week 1 audit)
# ----------------------------------------------------------------------------
SUPERSTORE_CONTROL = {"rows": 9994, "sales": 2297200.86, "profit": 286397.02}
RETAIL_RENAME = {
    "InvoiceNo": "invoice_no", "Invoice": "invoice_no", "StockCode": "stock_code",
    "Description": "description", "Quantity": "quantity", "InvoiceDate": "invoice_date",
    "UnitPrice": "unit_price", "Price": "unit_price", "CustomerID": "customer_id",
    "Customer ID": "customer_id", "Country": "country",
}
FEE_CODES = ["POST", "D", "M", "BANK CHARGES", "AMAZONFEE"]
BRAZIL_LAT = (-33.75, 5.28)
BRAZIL_LNG = (-73.99, -34.79)
RETAIL_DEDUP_KEY = ["invoice_no", "stock_code", "description", "quantity",
                    "invoice_date", "unit_price", "customer_id", "country"]
# Whitespace pattern that also matches the non-breaking space (U+00A0). The plain "\\s"
# pattern gives different results in different pandas versions (the Arrow-backed string type
# of newer pandas ignores U+00A0), so the character is listed explicitly to keep results identical.
WHITESPACE = "[\\s\u00a0]+"
OLIST_TIMESTAMPS = {
    "orders": ["order_purchase_timestamp", "order_approved_at", "order_delivered_carrier_date",
               "order_delivered_customer_date", "order_estimated_delivery_date"],
    "order_items": ["shipping_limit_date"],
    "order_reviews": ["review_creation_date", "review_answer_timestamp"],
}


def find_one(raw_dir, pattern):
    hits = sorted(glob.glob(os.path.join(raw_dir, "**", pattern), recursive=True))
    if not hits:
        raise FileNotFoundError(f"No file matching '{pattern}' under {raw_dir}")
    return hits[0]


def read_excel_fast(path, **kwargs):
    """Use the faster calamine reader when installed, otherwise the default reader."""
    try:
        return pd.read_excel(path, engine="calamine", **kwargs)
    except (ImportError, ValueError):
        return pd.read_excel(path, **kwargs)


def to_text_id(series):
    """Identifiers as text: 489434 / 489434.0 -> '489434'; 'C489449' stays as is."""
    return series.map(lambda v: str(int(v)) if isinstance(v, (float, np.floating)) and float(v).is_integer() else str(v))


def snake(name):
    return re.sub(r"[^0-9a-z]+", "_", name.strip().lower()).strip("_")


# ----------------------------------------------------------------------------
# Sample Superstore
# ----------------------------------------------------------------------------
def clean_superstore(path):
    raw = pd.read_csv(path, encoding="latin1")
    log = [{"step": "raw load", "rows": len(raw), "sales": round(raw["Sales"].sum(), 2),
            "profit": round(raw["Profit"].sum(), 2), "note": "latin1"}]

    def log_step(step, d, note=""):
        log.append({"step": step, "rows": len(d), "sales": round(d["sales"].sum(), 2),
                    "profit": round(d["profit"].sum(), 2), "note": note})

    df = raw.copy()
    df.columns = [snake(c) for c in df.columns]
    log_step("W2.02 snake_case columns", df)

    text_cols = [c for c in df.columns if not pd.api.types.is_numeric_dtype(df[c])]
    before = df[text_cols].copy()
    for c in text_cols:
        df[c] = df[c].str.replace(WHITESPACE, " ", regex=True).str.strip()
    changed = {c: int((before[c] != df[c]).sum()) for c in text_cols if (before[c] != df[c]).any()}
    log_step("W2.03 trim and collapse spaces", df, f"changed values: {changed}")

    df["order_date"] = pd.to_datetime(df["order_date"], format="%m/%d/%Y")
    df["ship_date"] = pd.to_datetime(df["ship_date"], format="%m/%d/%Y")
    df["ship_delay_days"] = (df["ship_date"] - df["order_date"]).dt.days
    log_step("W2.04/W2.11 dates and ship_delay_days", df)

    df["postal_code"] = df["postal_code"].astype(str).str.zfill(5)
    log_step("W2.05 postal_code as 5-char text", df)

    exact = int(df.duplicated().sum())
    df = df.drop_duplicates()
    other = [c for c in df.columns if c not in ("row_id", "ship_delay_days")]
    df["is_probable_duplicate"] = df.duplicated(subset=other, keep="first")
    log_step("W2.06 dedup and flag", df,
             f"exact duplicates removed: {exact}; probable duplicates flagged (kept): {int(df['is_probable_duplicate'].sum())}")

    df["is_loss_making"] = df["profit"] < 0
    df["line_margin_pct"] = (df["profit"] / df["sales"]).round(4)
    log_step("W2.12 margin flags", df, f"loss-making lines: {int(df['is_loss_making'].sum())}")

    assert len(df) == SUPERSTORE_CONTROL["rows"]
    assert round(df["sales"].sum(), 2) == SUPERSTORE_CONTROL["sales"]
    assert round(df["profit"].sum(), 2) == SUPERSTORE_CONTROL["profit"]
    assert df["row_id"].is_unique and df.isna().sum().sum() == 0
    assert (df["postal_code"].str.len() == 5).all() and (df["ship_delay_days"] >= 0).all()
    log_step("W2.18 assertions passed", df)
    return df, log


# ----------------------------------------------------------------------------
# UCI Online Retail and Online Retail II (same rules, optional 'sheet' column)
# ----------------------------------------------------------------------------
def clean_retail(raw, label):
    raw_rows = len(raw)
    raw_revenue = round((raw["Quantity" if "Quantity" in raw else "quantity"]
                         * raw["UnitPrice" if "UnitPrice" in raw else "Price"]).round(2).sum(), 2)
    log = [{"step": "raw load", "rows": raw_rows, "line_total_sum": raw_revenue, "note": label}]

    def log_step(step, d, note=""):
        log.append({"step": step, "rows": len(d), "line_total_sum": round(d["line_total"].sum(), 2), "note": note})

    rc = raw.rename(columns=RETAIL_RENAME)
    rc["invoice_no"] = to_text_id(rc["invoice_no"])
    rc["stock_code"] = to_text_id(rc["stock_code"])
    rc["customer_id"] = rc["customer_id"].astype("Int64").astype("string")
    before = rc[["description", "country"]].copy()
    for c in ["description", "country"]:
        rc[c] = rc[c].str.replace(WHITESPACE, " ", regex=True).str.strip()
    text_changes = {c: int((before[c].fillna("") != rc[c].fillna("")).sum()) for c in before}

    rc["line_total"] = (rc["quantity"] * rc["unit_price"]).round(2)
    rc["is_cancelled"] = rc["invoice_no"].str.startswith("C") | (rc["quantity"] < 0)
    rc["is_fee_adjustment"] = rc["stock_code"].isin(FEE_CODES)
    rc["is_price_anomaly"] = rc["unit_price"] <= 0
    rc["has_customer_id"] = rc["customer_id"].notna()
    rc["customer_id_label"] = rc["customer_id"].fillna("GUEST_UNKNOWN")
    flags = rc[["is_cancelled", "is_fee_adjustment", "is_price_anomaly"]].sum().to_dict()
    log_step("rename, text, ids, line_total, flags", rc,
             f"flags before dedup {flags}; guest lines {int((~rc['has_customer_id']).sum())}; text changes {text_changes}")

    dups = rc.duplicated(subset=RETAIL_DEDUP_KEY)  # keeps the first copy
    dup_rev = round(rc.loc[dups, "line_total"].sum(), 2)
    dup_by_sheet = rc.loc[dups, "sheet"].value_counts().to_dict() if "sheet" in rc else {}
    rc = rc.drop_duplicates(subset=RETAIL_DEDUP_KEY).reset_index(drop=True)
    log_step("exact deduplication", rc,
             f"removed {int(dups.sum())} rows, revenue {dup_rev}; by sheet {dup_by_sheet}")

    cols = ["invoice_no", "stock_code", "description", "quantity", "unit_price", "customer_id"]
    if "sheet" in rc:
        cols.append("sheet")
    anomaly_log = rc.loc[rc["is_price_anomaly"], cols]
    ok = ~rc["is_cancelled"] & ~rc["is_fee_adjustment"] & ~rc["is_price_anomaly"]
    log_step("summary", rc,
             f"net sales {round(rc.loc[ok, 'line_total'].sum(), 2)}; cancelled value "
             f"{round(rc.loc[rc['is_cancelled'], 'line_total'].sum(), 2)}; price anomaly rows {len(anomaly_log)}")

    assert abs(round(rc["line_total"].sum() + dup_rev, 2) - raw_revenue) < 0.01
    assert len(rc) == raw_rows - int(dups.sum())
    assert rc["invoice_no"].notna().all() and rc["stock_code"].notna().all()
    assert not rc["customer_id"].dropna().str.endswith(".0").any()
    log_step("assertions passed", rc)
    return rc, log, anomaly_log


# ----------------------------------------------------------------------------
# Olist
# ----------------------------------------------------------------------------
def clean_olist(raw_dir):
    ol = {}
    files = sorted(glob.glob(os.path.join(raw_dir, "**", "olist_*.csv"), recursive=True))
    files.append(find_one(raw_dir, "product_category_name_translation.csv"))
    for f in files:
        key = os.path.basename(f).replace("olist_", "").replace("_dataset.csv", "").replace(".csv", "")
        ol[key] = pd.read_csv(f)
    raw_rows = {k: len(v) for k, v in ol.items()}
    ctrl = {"price": round(ol["order_items"]["price"].sum(), 2),
            "freight": round(ol["order_items"]["freight_value"].sum(), 2),
            "payments": round(ol["order_payments"]["payment_value"].sum(), 2)}
    log = []

    def log_step(step, table, d, note=""):
        log.append({"step": step, "table": table, "rows": len(d), "note": note})

    for t, col in [("customers", "customer_zip_code_prefix"), ("sellers", "seller_zip_code_prefix"),
                   ("geolocation", "geolocation_zip_code_prefix")]:
        restored = int((ol[t][col] < 10000).sum())
        ol[t][col] = ol[t][col].astype(str).str.zfill(5)
        assert (ol[t][col].str.len() == 5).all()
        log_step("W2.05 ZIP prefix as 5-char text", t, ol[t], f"leading zero restored on {restored} rows")
    ol["products"] = ol["products"].rename(columns={"product_name_lenght": "product_name_length",
                                                    "product_description_lenght": "product_description_length"})

    for t, cols in OLIST_TIMESTAMPS.items():
        for c in cols:
            nulls_before = ol[t][c].isna().sum()
            ol[t][c] = pd.to_datetime(ol[t][c])
            assert ol[t][c].isna().sum() == nulls_before
        log_step("W2.04 timestamps parsed", t, ol[t], f"columns: {', '.join(cols)}")

    od = ol["orders"]
    od["is_delivered"] = od["order_status"] == "delivered"
    od["flag_approved_before_purchase"] = od["order_approved_at"] < od["order_purchase_timestamp"]
    od["flag_carrier_before_approval"] = od["order_delivered_carrier_date"] < od["order_approved_at"]
    od["flag_customer_before_carrier"] = od["order_delivered_customer_date"] < od["order_delivered_carrier_date"]
    od["flag_delivered_no_date"] = od["is_delivered"] & od["order_delivered_customer_date"].isna()
    od["flag_date_without_delivery"] = ~od["is_delivered"] & od["order_delivered_customer_date"].notna()
    flag_cols = [c for c in od.columns if c.startswith("flag_")]
    od["has_timestamp_issue"] = od[flag_cols].any(axis=1)
    od["actual_delivery_days"] = (od["order_delivered_customer_date"] - od["order_purchase_timestamp"]).dt.days
    od["delivery_delay_vs_est"] = (od["order_delivered_customer_date"] - od["order_estimated_delivery_date"]).dt.days
    od["is_late"] = od["order_delivered_customer_date"] > od["order_estimated_delivery_date"]
    log_step("W2.13/W2.14 sequence flags and delivery metrics", "orders", od,
             f"flags {od[flag_cols].sum().to_dict()}; orders with any issue {int(od['has_timestamp_issue'].sum())}")

    g = ol["geolocation"]
    in_brazil = (g["geolocation_lat"].between(*BRAZIL_LAT)) & (g["geolocation_lng"].between(*BRAZIL_LNG))
    geo = (g[in_brazil].groupby("geolocation_zip_code_prefix")
           .agg(lat=("geolocation_lat", "median"), lng=("geolocation_lng", "median"),
                state=("geolocation_state", lambda s: s.mode().iat[0]),
                n_points=("geolocation_lat", "size"))
           .reset_index().rename(columns={"geolocation_zip_code_prefix": "zip_code_prefix"}))
    assert geo["zip_code_prefix"].is_unique
    ol["geolocation_zip"] = geo
    log_step("W2.15 geolocation to one row per ZIP prefix", "geolocation_zip", geo,
             f"from {len(g)} rows; {int((~in_brazil).sum())} coordinates outside Brazil excluded; "
             f"{g['geolocation_zip_code_prefix'].nunique()} prefixes before, {len(geo)} after")

    tr = ol["product_category_name_translation"]
    tr.columns = ["product_category_name", "product_category_name_english"]
    assert tr["product_category_name"].is_unique
    pr = ol["products"].merge(tr, on="product_category_name", how="left")
    pr["category_en"] = pr["product_category_name_english"]
    pr.loc[pr["product_category_name"].notna() & pr["category_en"].isna(), "category_en"] = "other_unmapped"
    pr.loc[pr["product_category_name"].isna(), "category_en"] = "unknown"
    assert len(pr) == len(ol["products"])
    ol["products"] = pr
    log_step("W2.16 English category names", "products", pr,
             f"other_unmapped {int((pr['category_en'] == 'other_unmapped').sum())}; "
             f"unknown {int((pr['category_en'] == 'unknown').sum())}")

    rv = ol["order_reviews"].sort_values(["order_id", "review_answer_timestamp", "review_creation_date"])
    rv_order = rv.groupby("order_id").tail(1).reset_index(drop=True)
    assert rv_order["order_id"].is_unique
    ol["order_reviews_latest"] = rv_order
    log_step("one review per order (latest answer)", "order_reviews_latest", rv_order,
             f"from {len(rv)} reviews on {rv['order_id'].nunique()} orders")

    assert ol["orders"]["order_id"].is_unique
    for t in ["customers", "order_items", "order_payments", "order_reviews", "orders", "products", "sellers"]:
        assert len(ol[t]) == raw_rows[t], t
        log_step("row count conserved", t, ol[t])
    assert round(ol["order_items"]["price"].sum(), 2) == ctrl["price"]
    assert round(ol["order_items"]["freight_value"].sum(), 2) == ctrl["freight"]
    assert round(ol["order_payments"]["payment_value"].sum(), 2) == ctrl["payments"]
    log_step("control totals conserved", "order_items/order_payments", ol["order_items"],
             f"price {ctrl['price']}; freight {ctrl['freight']}; payments {ctrl['payments']}")
    return ol, log


# ----------------------------------------------------------------------------
# Runner
# ----------------------------------------------------------------------------
def save_log(rows, path):
    pd.DataFrame(rows).to_csv(path, index=False)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--raw-dir", default="raw")
    p.add_argument("--out-dir", default="cleaned")
    p.add_argument("--only", nargs="+", choices=["superstore", "uci", "retail2", "olist"],
                   help="run only some datasets (default: all)")
    a = p.parse_args(argv)
    todo = a.only or ["superstore", "uci", "retail2", "olist"]
    os.makedirs(a.out_dir, exist_ok=True)

    if "superstore" in todo:
        df, log = clean_superstore(find_one(a.raw_dir, "*uperstore*.csv"))
        df.to_csv(os.path.join(a.out_dir, "superstore_clean.csv"), index=False)
        df.to_parquet(os.path.join(a.out_dir, "superstore_clean.parquet"), index=False)
        save_log(log, os.path.join(a.out_dir, "cleaning_log_superstore.csv"))
        print(f"superstore: {df.shape}")

    if "uci" in todo:
        raw = read_excel_fast(find_one(a.raw_dir, "Online Retail.xlsx"))
        u, log, anomalies = clean_retail(raw, "Online Retail.xlsx")
        u.to_parquet(os.path.join(a.out_dir, "uci_clean.parquet"), index=False)
        anomalies.to_csv(os.path.join(a.out_dir, "uci_price_anomalies.csv"), index=False)
        save_log(log, os.path.join(a.out_dir, "cleaning_log_uci.csv"))
        print(f"uci: {u.shape}")

    if "retail2" in todo:
        sheets = read_excel_fast(find_one(a.raw_dir, "online_retail_II.xlsx"), sheet_name=None)
        raw = pd.concat([s.assign(sheet=n) for n, s in sheets.items()], ignore_index=True)
        rc, log, anomalies = clean_retail(raw, "online_retail_II.xlsx")
        rc.to_parquet(os.path.join(a.out_dir, "retail2_clean.parquet"), index=False)
        anomalies.to_csv(os.path.join(a.out_dir, "retail2_price_anomalies.csv"), index=False)
        save_log(log, os.path.join(a.out_dir, "cleaning_log_retail2.csv"))
        print(f"retail2: {rc.shape}")

    if "olist" in todo:
        ol, log = clean_olist(a.raw_dir)
        folder = os.path.join(a.out_dir, "olist_clean")
        os.makedirs(folder, exist_ok=True)
        for k, v in ol.items():
            if k != "geolocation":
                v.to_parquet(os.path.join(folder, f"{k}.parquet"), index=False)
        shutil.make_archive(os.path.join(a.out_dir, "olist_clean"), "zip", folder)
        save_log(log, os.path.join(a.out_dir, "cleaning_log_olist.csv"))
        print(f"olist: {len(ol)} tables")
    print("Pipeline finished: all assertions passed")


if __name__ == "__main__":
    sys.exit(main())
