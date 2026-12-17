"""Навчання та порівняння моделей. Результат — файл model.joblib."""
from pathlib import Path

import joblib
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import classification_report, f1_score
from sklearn.model_selection import StratifiedKFold, cross_val_predict
from sklearn.pipeline import Pipeline

DATA = Path(__file__).parent / "data"


def load_data() -> pd.DataFrame:
    df = pd.read_csv(DATA / "ua_seed.csv")
    # Необов'язково: додаємо англійський SMS Spam Collection, якщо файл є
    sms = DATA / "sms.tsv"
    if sms.exists():
        en = pd.read_csv(sms, sep="\t", names=["label", "text"])
        en["label"] = (en["label"] == "spam").astype(int)
        df = pd.concat([df, en], ignore_index=True)
    return df


def make_pipeline(classifier) -> Pipeline:
    # char_wb: символьні n-грами добре працюють з відмінками української
    vec = TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 5),
                          min_df=2, lowercase=True, sublinear_tf=True)
    return Pipeline([("tfidf", vec), ("clf", classifier)])


def main():
    df = load_data()
    X, y = df["text"], df["label"]
    print(f"Прикладів: {len(df)} (загроз: {y.sum()}, звичайних: {(y == 0).sum()})\n")

    models = {
        "LogisticRegression": LogisticRegression(max_iter=1000, class_weight="balanced"),
        "RandomForest": RandomForestClassifier(n_estimators=300, random_state=42,
                                               class_weight="balanced"),
    }
    cv = StratifiedKFold(n_splits=5, shuffle=True, random_state=42)

    best_name, best_f1 = None, -1
    for name, clf in models.items():
        pred = cross_val_predict(make_pipeline(clf), X, y, cv=cv)
        f1 = f1_score(y, pred)
        print(f"=== {name} (5-fold крос-валідація) ===")
        print(classification_report(y, pred, target_names=["норма", "загроза"]))
        if f1 > best_f1:
            best_name, best_f1 = name, f1

    print(f"Найкраща модель за крос-валідацією: {best_name} (F1 = {best_f1:.3f})")
    print("Увага: це оцінка на наявному наборі даних; перед практичним "
          "використанням потрібен окремий тестовий набір і перевірка помилок.")
    final = make_pipeline(models[best_name]).fit(X, y)
    joblib.dump(final, Path(__file__).parent / "model.joblib")
    print("Модель збережено у model.joblib")


if __name__ == "__main__":
    main()
