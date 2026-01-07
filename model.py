# ====== 1. IMPORTS ======
import pandas as pd
import joblib
import io
import numpy as np
from google.colab import files
from sklearn.model_selection import train_test_split, cross_val_score
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import accuracy_score, classification_report, confusion_matrix

print("="*60)
print(" STRESS DETECTION MODEL TRAINING")
print(" Python 3.13 Compatible Version")
print("="*60)

# ====== 2. DATASET UPLOAD (COLAB) ======
print("\n📂 Please upload your CSV dataset")

uploaded = files.upload()

if not uploaded:
    raise FileNotFoundError("❌ No dataset uploaded.")

dataset_name = next(iter(uploaded))
dataset_path = io.BytesIO(uploaded[dataset_name])

print(f"✅ Dataset selected: {dataset_name}")

# ====== 3. LOAD DATA ======
print("\n📊 Loading dataset...")
df = pd.read_csv(dataset_path)

print(f"   Total samples: {len(df)}")
print(f"   Columns: {list(df.columns)}")
print(f"   Stress distribution:\n{df['stress_label'].value_counts()}")

X = df.drop(columns=["timestamp", "stress_label", "stress_level_desc"])
y = df["stress_label"]

# One-hot encoding for categorical features
X = pd.get_dummies(X, drop_first=True)

print(f"\n✅ Features prepared: {X.shape[1]} features")
print(f"   Feature names: {list(X.columns[:5])}... (showing first 5)")

# ====== 4. TRAIN–TEST SPLIT ======
print("\n📂 Splitting data...")
X_train, X_test, y_train, y_test = train_test_split(
    X,
    y,
    test_size=0.2,
    random_state=42,
    stratify=y
)

print(f"   Training samples: {len(X_train)}")
print(f"   Testing samples: {len(X_test)}")

# ====== 5. RANDOM FOREST (ANTI-OVERFITTING SETTINGS) ======
print("\n🌲 Configuring Random Forest...")
model = RandomForestClassifier(
    n_estimators=150,        # reduced for Pi
    max_depth=8,             # controls overfitting
    min_samples_leaf=10,     # prevents memorization
    min_samples_split=20,
    random_state=42,
    n_jobs=-1
)

print("   Estimators: 150")
print("   Max depth: 8")
print("   Min samples per leaf: 10")

print("\n🚀 Training the model...")
model.fit(X_train, y_train)
print("✅ Training complete!")

# ====== 6. OVERFITTING CHECK ======
print("\n📊 Evaluating model...")

train_acc = accuracy_score(y_train, model.predict(X_train))
test_acc = accuracy_score(y_test, model.predict(X_test))
gap = train_acc - test_acc

print("\n" + "="*60)
print(" ACCURACY RESULTS")
print("="*60)
print(f"Train Accuracy : {train_acc:.4f} ({train_acc*100:.2f}%)")
print(f"Test Accuracy  : {test_acc:.4f} ({test_acc*100:.2f}%)")
print(f"Accuracy Gap   : {gap:.4f}")

# Cross-validation (true generalization check)
print("\n🔄 Running 5-fold cross-validation...")
cv_scores = cross_val_score(model, X_train, y_train, cv=5)
print(f"CV Accuracy: {cv_scores.mean():.4f} ± {cv_scores.std():.4f}")

# Overfitting decision
print("\n" + "="*60)
if gap > 0.08:
    print("⚠️  WARNING: Model shows signs of overfitting")
    print(f"   Gap is {gap:.4f} (threshold: 0.08)")
else:
    print("✅ Model is well-generalized (no overfitting detected)")
print("="*60)

# Classification Report
print("\n📋 Classification Report:")
print("-"*60)
y_pred = model.predict(X_test)
print(classification_report(y_test, y_pred, target_names=['No Stress', 'Stress']))

# Confusion Matrix
print("\n📊 Confusion Matrix:")
print("-"*60)
cm = confusion_matrix(y_test, y_pred)
print(cm)
print(f"\nTrue Negatives:  {cm[0,0]}")
print(f"False Positives: {cm[0,1]}")
print(f"False Negatives: {cm[1,0]}")
print(f"True Positives:  {cm[1,1]}")

# Feature Importance
print("\n🔍 Top 5 Most Important Features:")
print("-"*60)
feature_importance = pd.DataFrame({
    'feature': X.columns,
    'importance': model.feature_importances_
}).sort_values('importance', ascending=False)

for idx, row in feature_importance.head(5).iterrows():
    print(f"   {row['feature']:<25} {row['importance']:.4f}")

# ====== 7. SAVE MODEL (PI-READY + PYTHON 3.13 COMPATIBLE) ======
print("\n" + "="*60)
print(" SAVING MODEL")
print("="*60)

model_file = "stress_model_v2.pkl"
features_file = "feature_names_v2.pkl"

print("\n💾 Saving model with Python 3.13 compatibility...")
print("   Using pickle protocol 4 (Python 3.4+ compatible)")

# Save with protocol=4 for Python 3.13 compatibility
joblib.dump(model, model_file, compress=3, protocol=4)
joblib.dump(X.columns.tolist(), features_file, compress=3, protocol=4)

print(f"✅ Model saved: {model_file}")
print(f"✅ Features saved: {features_file}")

# Verify files were created
import os
print(f"\n📏 File sizes:")
print(f"   {model_file}: {os.path.getsize(model_file)/1024:.1f} KB")
print(f"   {features_file}: {os.path.getsize(features_file)/1024:.1f} KB")

# ====== 8. DOWNLOAD TO YOUR COMPUTER ======
print("\n" + "="*60)
print(" DOWNLOADING FILES")
print("="*60)
print("\n📥 Click the links below to download:")

files.download(model_file)
files.download(features_file)

print("\n" + "="*60)
print(" ✅ TRAINING COMPLETE!")
print("="*60)
print("\n📋 Summary:")
print(f"   • Test Accuracy: {test_acc*100:.2f}%")
print(f"   • Model Size: {os.path.getsize(model_file)/1024:.1f} KB")
print(f"   • Features: {len(X.columns)}")
print(f"   • Compatible: Python 3.4 - 3.13")
print("\n🍃 Model is lightweight and ready for Raspberry Pi!")
print("\n📝 Next Steps on Raspberry Pi:")
print("   1. Transfer both .pkl files to your Pi")
print("   2. cd ~/lm35_env/stress_models")
print("   3. mv stress_model_v2.pkl stress_model.pkl")
print("   4. mv feature_names_v2.pkl feature_names.pkl")
print("   5. python gui.py")
print("\n🤍 May your system bring peace and clarity.")
print("="*60)
