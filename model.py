print("\n" + "=" * 55)
print("          NO NEED TO USE THE MODEL RN")
print("=" * 55)

import os
import pickle
import numpy as np
import pandas as pd
from sklearn.model_selection import train_test_split
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import classification_report, average_precision_score ,confusion_matrix, precision_score, recall_score, f1_score, roc_auc_score
from imblearn.over_sampling import SMOTE

REAL_DATA_PATH = "data/creditcard.csv"
MODEL_PATH = "data/fraud_model.pkl"


def extract_features(sender_id, receiver_id, amount):
    """
    Translates live user metrics into the 30-feature shape (Time, Amount, V1-V28) 
    expected by the production Kaggle model.
    """
    # 1. Calculate Elapsed Time (Seconds from start of a mock 48-hour cycle)
    now = pd.Timestamp.now()
    seconds_today = (now.hour * 3600) + (now.minute * 60) + now.second
    
    # 2. Structure base placeholder vectors for V1 to V28
    # If the user tries to send an unusually massive amount, simulate anomalous PCA values
    if amount > 25000 or now.hour in [22, 23, 0, 1]:

        # Generate highly anomalous vectors matching real fraud distributions
        v_vectors = {f'V{i}': np.random.uniform(-10.0, -2.0) for i in range(1, 29)}
    else:
        # Standard human spending behavior baseline (centered close to 0)
        v_vectors = {f'V{i}': np.random.uniform(-0.5, 0.5) for i in range(1, 29)}
        
    # 3. Compile the exact 30 features in proper structural order
    features = {
        'Time': float(seconds_today),
        'Amount': float(amount)
    }
    features.update(v_vectors)
    
    return features


def train_model_on_real_data():
    if not os.path.exists(REAL_DATA_PATH):
        print(f"❌ Error: Please download 'creditcard.csv' from Kaggle and place it in '{REAL_DATA_PATH}'")
        return

    print("📖 Loading real-world Kaggle credit card dataset...")
    df = pd.read_csv(REAL_DATA_PATH)
    
    # UPGRADE: Dynamic list compression to extract all V1-V28 columns + Amount + Time
    v_features = [f'V{i}' for i in range(1, 29)]
    selected_features = ['Amount', 'Time'] + v_features
    
    X = df[selected_features]
    y = df['Class']
    
    print(f"Original distribution: Legit (0) = {sum(y==0)}, Fraud (1) = {sum(y==1)}")
    
    # Clean train-test split
    X_train, X_test, y_train, y_test = train_test_split(X, y, test_size=0.2, random_state=42, stratify=y)
    
    print("🧬 Applying SMOTE to synthesize minority fraud vectors...")
    smote = SMOTE(random_state=42)
    X_train_resampled, y_train_resampled = smote.fit_resample(X_train, y_train)
    
    print("🏋️ Training Full-Scale Random Forest Guard (This might take a minute)...")
    # Increased max_depth slightly to allow the forest to map the complex multi-dimensional features
    model = RandomForestClassifier(n_estimators=100, max_depth=15, random_state=42, n_jobs=-1)
    model.fit(X_train_resampled, y_train_resampled)
    
    # Performance Extraction
    probabilities = model.predict_proba(X_test)[:, 1]
    predictions = model.predict(X_test)
    
    auprc_score = average_precision_score(y_test, probabilities)
    
    print("\n📊 --- REAL-WORLD MODEL PERFORMANCE (ALL FEATURES + SMOTE) ---")
    print(classification_report(y_test, predictions, target_names=["Legit (0)", "Fraud (1)"]))
    
    print("=" * 51)
    print(f" 🎯 **Area Under Precision-Recall Curve (AUPRC): {auprc_score:.4f}** ")
    print("=" * 51)
    print(" (Note: A perfect fraud engine scores a 1.0000 AUPRC)\n")
    
    with open(MODEL_PATH, 'wb') as f:
        pickle.dump(model, f)
    print(f"📦 Advanced production binary written to {MODEL_PATH}")


def predict_fraud_risk(feature_dict):
    """
    Loads the real-world trained model binary and classifies if the incoming 
    30-feature vector is an anomaly/fraud (1) or safe (0).
    """
    if not os.path.exists(MODEL_PATH):
        print("[SYSTEM LOG]: Model binary not found. Training from dataset first...")
        train_model_on_real_data()
        
    with open(MODEL_PATH, 'rb') as f:
        model = pickle.load(f)
        
    # Convert the 30-feature dictionary into a clean 1-row Pandas DataFrame
    input_df = pd.DataFrame([feature_dict])
    
    # Ensure the columns are passed to the model in the exact order it was trained on
    v_features = [f'V{i}' for i in range(1, 29)]
    ordered_columns = ['Amount', 'Time'] + v_features
    input_df = input_df[ordered_columns]
    
    # Generate the prediction (0 or 1)
    prediction = model.predict(input_df)
    return int(prediction[0])

def evaluate_saved_model(threshold=0.5):

    if not os.path.exists(REAL_DATA_PATH):
        print("Dataset not found:", REAL_DATA_PATH)
        return

    if not os.path.exists(MODEL_PATH):
        print("Model not found. Train the model first.")
        return

    print("\nLoading dataset and trained model...")

    df = pd.read_csv(REAL_DATA_PATH)

    v_features = [f'V{i}' for i in range(1, 29)]
    selected_features = ['Amount', 'Time'] + v_features

    X = df[selected_features]
    y = df['Class']

    # Recreate the original train-test split
    _, X_test, _, y_test = train_test_split(
        X,
        y,
        test_size=0.2,
        random_state=42,
        stratify=y
    )

    # Load the trained model
    with open(MODEL_PATH, 'rb') as f:
        model = pickle.load(f)

    # Obtain fraud probabilities
    probabilities = model.predict_proba(X_test)[:, 1]

    # Apply configurable classification threshold
    predictions = (probabilities >= threshold).astype(int)

    print("\n" + "=" * 55)
    print("          FRAUD MODEL EVALUATION")
    print("=" * 55)

    print(f"\nClassification threshold: {threshold}")

    print("\nClassification Report:")
    print(
        classification_report(
            y_test,
            predictions,
            target_names=["Legitimate", "Fraud"],
            zero_division=0
        )
    )

    print("\nConfusion Matrix:")
    cm = confusion_matrix(y_test, predictions)
    print(cm)

    tn, fp, fn, tp = cm.ravel()

    print("\nDetailed Results:")
    print(f"True Negatives  : {tn}")
    print(f"False Positives : {fp}")
    print(f"False Negatives : {fn}")
    print(f"True Positives  : {tp}")

    print("\nAdditional Metrics:")
    print(f"Precision       : {precision_score(y_test, predictions, zero_division=0):.4f}")
    print(f"Recall          : {recall_score(y_test, predictions, zero_division=0):.4f}")
    print(f"AUPRC           : {average_precision_score(y_test, probabilities):.4f}")

    # Show some actual test predictions
    results = X_test.copy()
    results["Actual"] = y_test.values
    results["Fraud_Probability"] = probabilities
    results["Predicted"] = predictions

        # Inspect fraudulent transactions the model missed
    missed_fraud = results[
        (results["Actual"] == 1) &
        (results["Predicted"] == 0)
    ]

    print("\n--- MISSED FRAUDULENT TRANSACTIONS ---")
    print(missed_fraud[
        ["Amount", "Fraud_Probability"]
    ].to_string())

    # Inspect legitimate transactions incorrectly flagged
    false_alarms = results[
        (results["Actual"] == 0) &
        (results["Predicted"] == 1)
    ]

    print("\n--- FALSE POSITIVES ---")
    print(false_alarms[
        ["Amount", "Fraud_Probability"]
    ].head(20).to_string())


    print("\n--- THRESHOLD COMPARISON ---")

    for threshold in [0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9]:

        threshold_predictions = (
            probabilities >= threshold
        ).astype(int)

        precision = precision_score(
            y_test,
            threshold_predictions,
            zero_division=0
        )

        recall = recall_score(
            y_test,
            threshold_predictions,
            zero_division=0
        )

        f1 = f1_score(
            y_test,
            threshold_predictions,
            zero_division=0
        )

        print(
            f"Threshold: {threshold:.1f} | "
            f"Precision: {precision:.4f} | "
            f"Recall: {recall:.4f} | "
            f"F1: {f1:.4f}"
        )

    print("\nSample Predictions:")
    print(
        results[
            ["Amount", "Actual", "Fraud_Probability", "Predicted"]
        ].head(15).to_string(index=False)
    )

    # Display most influential features
    if hasattr(model, "feature_importances_"):
        importance = pd.Series(
            model.feature_importances_,
            index=selected_features
        ).sort_values(ascending=False)

        print("\nTop 10 Important Features:")
        print(importance.head(10))

#if __name__ == "__main__":
#    evaluate_saved_model()
    
#if __name__ == "__main__":
#    train_model_on_real_data()
features = extract_features("USER_A", "USER_B", 3000000000)

print("Amount:", features["Amount"])
print("Time:", features["Time"])
print("V1:", features["V1"])
print("V14:", features["V14"])

result = predict_fraud_risk(features)

print("Prediction:", "Fraud" if result == 1 else "Legitimate")