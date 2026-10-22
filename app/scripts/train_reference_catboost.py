"""
Обучение CatBoost на вручную проставленных реперных ценах
(plate_training_features в локальной БД — см. data/exports/*.xlsx и
историю подготовки датасета), а не на спарсенных ценах с сайтов, как
в train_price_model.py/train_price_model_v2.py.

Признаки почти целиком категориальные (буква-категория, цифра-
категория, регион, сырые серия/номер) — CatBoost ест их нативно, без
one-hot и без ручного словаря "неизвестная категория", как в
app/similarity/price_model.py.

Цель — log(price) (та же конвенция, что и в price_model.py/_v2).

Результат НЕ трогает прод (models/*.joblib, /predict-price-boosting*):
сохраняется в data/exports/, отдельно от обученных на сайтовых ценах
моделей.

Запуск (локально, без Docker — тренировочная таблица только в
локальной БД):
    python3 app/scripts/train_reference_catboost.py
"""

import json
import os

import numpy as np
import psycopg2
from catboost import CatBoostRegressor, Pool
from dotenv import load_dotenv
from sklearn.metrics import mean_absolute_error, r2_score
from sklearn.model_selection import train_test_split

load_dotenv()

DATABASE_URL = (
    f"postgresql://{os.environ['POSTGRES_USER']}:{os.environ['POSTGRES_PASSWORD']}"
    f"@localhost:5432/{os.environ['POSTGRES_DB']}"
)

CAT_FEATURES = [
    "letter_category",
    "digit_category",
    "region",
    "region_area",
    "region_era",
    "series",
    "number",
]

MODEL_PATH = "data/exports/catboost_reference_model.cbm"
METRICS_PATH = "data/exports/catboost_reference_metrics.json"


def load_data():
    conn = psycopg2.connect(DATABASE_URL)
    cur = conn.cursor()
    cur.execute(f"""
        SELECT {", ".join(CAT_FEATURES)}, log_price
        FROM plate_training_features
    """)
    rows = cur.fetchall()
    conn.close()

    X = [[("" if v is None else str(v)) for v in row[:-1]] for row in rows]
    y = [float(row[-1]) for row in rows]
    return X, y


def main():
    X, y = load_data()
    print(f"строк: {len(X)}")

    # =================================================================
    # Этап 1: train/test-сплит — только чтобы честно оценить качество
    # (R2/MAE/MAPE на НЕвиданных строках) и подобрать iterations через
    # early stopping. Эта модель никуда не сохраняется — она только
    # для метрик.
    # =================================================================

    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=0.2, random_state=42
    )

    train_pool = Pool(X_train, y_train, cat_features=list(range(len(CAT_FEATURES))))
    test_pool = Pool(X_test, y_test, cat_features=list(range(len(CAT_FEATURES))))

    params = dict(
        loss_function="RMSE",
        learning_rate=0.03,
        depth=6,
        l2_leaf_reg=5,
        random_seed=42,
        verbose=200,
    )

    eval_model = CatBoostRegressor(
        iterations=10000,
        early_stopping_rounds=150,
        **params,
    )

    eval_model.fit(train_pool, eval_set=test_pool)

    best_iterations = eval_model.get_best_iteration()

    pred_log = eval_model.predict(test_pool)
    r2 = r2_score(y_test, pred_log)
    mae_log = mean_absolute_error(y_test, pred_log)

    pred_price = np.exp(pred_log)
    actual_price = np.exp(y_test)
    mae_price = mean_absolute_error(actual_price, pred_price)
    mape = float(np.mean(np.abs((actual_price - pred_price) / actual_price)) * 100)

    print(f"[валидация] лучшая итерация: {best_iterations}")
    print(f"[валидация] R2 (log price): {r2:.3f}")
    print(f"[валидация] MAE (log price): {mae_log:.3f}")
    print(f"[валидация] MAE (₽): {mae_price:,.0f}")
    print(f"[валидация] MAPE: {mape:.1f}%")

    # =================================================================
    # Этап 2: прод-модель — на ВСЁМ датасете (без отложенной части),
    # число итераций — из этапа 1 (там, где валидационная ошибка была
    # минимальна, до переобучения). Early stopping здесь невозможен
    # (нет отложенных данных, на которых его считать), поэтому берём
    # ровно столько итераций, сколько уже подтверждено валидацией.
    # =================================================================

    full_pool = Pool(X, y, cat_features=list(range(len(CAT_FEATURES))))

    model = CatBoostRegressor(
        iterations=best_iterations,
        **params,
    )

    model.fit(full_pool)

    importances = dict(zip(CAT_FEATURES, model.get_feature_importance(full_pool)))

    print("\n[прод] Feature importance (обучена на всех строках):")
    for name, imp in sorted(importances.items(), key=lambda x: -x[1]):
        print(f"  {name}: {imp:.1f}")

    model.save_model(MODEL_PATH)

    with open(METRICS_PATH, "w", encoding="utf-8") as f:
        json.dump({
            "n_samples": len(X),
            "n_train_validation": len(X_train),
            "n_test_validation": len(X_test),
            "iterations": best_iterations,
            "r2_log_holdout": r2,
            "mae_log_holdout": mae_log,
            "mae_rub_holdout": mae_price,
            "mape_pct_holdout": mape,
            "feature_importance": importances,
            "cat_features": CAT_FEATURES,
            "note": (
                "Метрики (r2/mae/mape) посчитаны на отложенной части "
                "этапа валидации — сама сохранённая модель обучена "
                "на ВСЕХ строках (прод-версия)."
            ),
        }, f, ensure_ascii=False, indent=2)

    print(f"\nпрод-модель (на всех {len(X)} строках) сохранена: {MODEL_PATH}")
    print(f"метрики (с валидации) сохранены: {METRICS_PATH}")


if __name__ == "__main__":
    main()
