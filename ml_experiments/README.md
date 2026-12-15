# Smart Campus Management System – ML Experiments

## 1. Project Overview

This module develops and evaluates machine learning models to predict a student's Semester End Examination (SEE) marks for individual subjects.

The objective is to predict numerical SEE marks out of 50 using academic performance indicators.

This module is intentionally kept separate from the main Smart Campus Management System. The trained model has not been integrated into the live student or faculty dashboards because it has not yet been validated using real engineering-college student records.

## 2. Machine Learning Task

**Problem type:** Supervised Learning – Regression

**Target variable:** `Actual_SEE_Marks`

**Target range:** 0–50

Regression is used because the objective is to predict numerical examination marks rather than assign predefined categories.

Classification metrics and confusion matrices are also generated as a secondary analysis by converting predicted and actual SEE marks into illustrative performance categories.

## 3. Dataset Information

The experiments use a synthetic VTU-oriented student-subject dataset.

**Dataset file:**

`D:\Downloads\Smart_Campus_VTU_Student_Subject_Dataset_3000.csv`

**Dataset statistics:**

| Property | Value |
|---|---:|
| Total records | 3,000 |
| Unique students | 300 |
| Synthetic subjects | 20 |
| Columns | 12 |
| Subjects per student | 7–13 |
| Missing values | 0 |
| Duplicate student-subject records | 0 |

Each row represents one student's performance in one subject.

### Dataset Features

| Column | Description |
|---|---|
| Student_ID | Unique synthetic student identifier |
| Previous_CGPA | Student's previous CGPA |
| Backlog_Count | Number of backlogs |
| Subject_ID | Synthetic subject identifier |
| Subject_Credits | Credits assigned to the subject |
| Attendance_Percentage | Attendance percentage |
| IA_Test_1_Marks | Internal Assessment Test 1 marks |
| IA_Test_2_Marks | Internal Assessment Test 2 marks |
| IAT_Marks | Internal Assessment Test marks |
| CCE_Marks | CCE marks |
| Total_CIE_Marks | Total Continuous Internal Evaluation marks |
| Actual_SEE_Marks | Actual SEE marks and regression target |

`Student_ID` is used for group-based dataset splitting and is not a model input.

`Actual_SEE_Marks` is the target variable and is never used as an input feature.

### Important Dataset Limitation

The dataset is synthetic and was created for academic experimentation.

It is not collected from actual VTU students or college examination records.

Subject identifiers and credits are illustrative. Relationships learned from this dataset may partly reflect the rules used when generating the synthetic records.

Therefore, the experimental results must not be presented as proven real-world predictive performance.

## 4. Selected Machine Learning Algorithms

Three regression algorithms are compared.

### 1. Linear Regression

A linear regression algorithm used as an interpretable baseline.

It models the relationship between academic input features and SEE marks.

### 2. Decision Tree Regressor

A non-linear regression algorithm that learns decision rules and relationships between input features.

It can capture interactions that a simple linear model may not represent.

### 3. Random Forest Regressor

An ensemble of decision trees.

It combines predictions from multiple trees and can capture complex non-linear relationships.

### Ensemble Experiments

In addition to the three individual models, four equal-weight prediction combinations are evaluated using `VotingRegressor`.

1. Linear Regression + Decision Tree
2. Linear Regression + Random Forest
3. Decision Tree + Random Forest
4. All Three Models

A total of seven model configurations are evaluated for each feature experiment.

## 5. Feature Selection Experiments

Four feature combinations are compared.

The baseline features are:

- Previous_CGPA
- Backlog_Count
- Attendance_Percentage
- Total_CIE_Marks

| Experiment | Features |
|---|---|
| A | Baseline features |
| B | Baseline + Subject_ID |
| C | Baseline + Subject_Credits |
| D | Baseline + Subject_ID + Subject_Credits |

These experiments help evaluate whether subject identity and subject credits contribute useful information to SEE prediction.

Four feature experiments × seven model configurations = 28 models.

## 6. Data Leakage Prevention

The dataset contains multiple subject records for each student.

A normal row-wise random split could place records belonging to the same student in both training and testing datasets.

This could produce misleading evaluation results.

To prevent this problem, `GroupShuffleSplit` is used with `Student_ID` as the grouping variable.

The dataset is divided into three groups:

| Dataset | Students | Records | Purpose |
|---|---:|---:|---|
| Training | 210 | 2,111 | Model training |
| Validation | 45 | 444 | Model comparison and selection |
| Testing | 45 | 445 | Final independent evaluation |
| Total | 300 | 3,000 | |

The split is approximately 70% training, 15% validation and 15% testing by student.

Student overlap between the three datasets is zero.

Preprocessing is fitted during model training, not using the validation or testing data.

## 7. Model Training and Evaluation Methodology

The experiments follow these steps:

1. Inspect and validate the dataset.
2. Create student-wise training, validation and testing sets.
3. Train 28 models using training data only.
4. Evaluate all 28 models using validation data.
5. Compare their regression metrics.
6. Select the model with the lowest validation RMSE.
7. Retrain the selected model using training and validation data together.
8. Evaluate the selected model using the untouched testing data.

The final testing dataset is not used for selecting the best model.

### Evaluation Metrics

**Mean Absolute Error (MAE)**

Measures the average absolute difference between actual and predicted SEE marks.

Lower MAE is better.

**Root Mean Squared Error (RMSE)**

Measures prediction errors while giving larger errors greater importance.

Lower RMSE is better.

**R² Score**

Measures how much variation in the target marks is explained by the model.

A higher R² is generally better. A negative value indicates performance worse than predicting the target mean.

Regression metrics are the primary measures because SEE prediction is a regression task.

### Secondary Classification Evaluation

SEE predictions are also converted into four illustrative categories:

| Category | SEE Marks |
|---|---|
| Low | 0 to less than 20 |
| Average | 20 to less than 30 |
| Good | 30 to less than 40 |
| Excellent | 40 to 50 |

Accuracy, precision, recall, F1-score and confusion matrices are generated.

These categories are only for experimental analysis. They are not official VTU grades, grade-point thresholds or pass/fail rules.

## 8. Experimental Results

### Selected Model

The model selected using validation RMSE was:

**Experiment C – Linear Regression + Random Forest**

Its input features are:

- Previous_CGPA
- Backlog_Count
- Attendance_Percentage
- Total_CIE_Marks
- Subject_Credits

### Validation Results

| Metric | Result |
|---|---:|
| MAE | 4.3908 |
| RMSE | 5.5366 |
| R² | 0.5628 |

### Final Testing Results

After selection, the model was retrained using the combined training and validation datasets.

| Metric | Final Result |
|---|---:|
| MAE | 4.4317 |
| RMSE | 5.5943 |
| R² | 0.4456 |
| Secondary classification accuracy | 62.92% |

The final test results represent performance on the 445 testing records belonging to 45 previously unseen students.

These results apply only to the current synthetic dataset and experimental setup.

## 9. Prediction Module

The `predictor.py` module provides an interface for making individual SEE predictions.

It loads the final model:

`ml_experiments/outputs/train_val_test/best_model_overall.joblib`

Required input features:

| Feature | Current validation range |
|---|---|
| Previous_CGPA | 0–10 |
| Backlog_Count | Non-negative whole number |
| Attendance_Percentage | 0–100 |
| Total_CIE_Marks | 0–50 |
| Subject_Credits | 1–4 |

The predictor validates the inputs and returns predicted SEE marks constrained to the 0–50 range.

The current subject-credit input range reflects the synthetic dataset and must be reviewed before using actual institutional subject-credit data.

## 10. Important Output Files

New experimental artifacts are stored separately from earlier experiments:

`ml_experiments/outputs/train_val_test/`

| File | Purpose |
|---|---|
| `experiment_A__*.joblib` | Models trained for Experiment A |
| `experiment_B__*.joblib` | Models trained for Experiment B |
| `experiment_C__*.joblib` | Models trained for Experiment C |
| `experiment_D__*.joblib` | Models trained for Experiment D |
| `validation_regression_comparison.csv` | Regression comparison using validation data |
| `validation_classification_metrics.csv` | Classification metrics using validation data |
| `validation_confusion_matrix_*.csv` | Validation confusion matrices |
| `best_model_overall.joblib` | Final selected and retrained model |
| `final_test_metrics.csv` | Final testing metrics |
| `final_test_confusion_matrix.csv` | Final testing confusion matrix |
| `final_test_predictions.csv` | Actual and predicted testing values |
| `test_cases_experiment_C.csv` | Sample prediction test cases |

## 11. Running the Experiments

Run the following commands from the `smart-campus-management-system` project root with the Python virtual environment activated.

### Inspect the Dataset

```powershell
python -m ml_experiments.inspect_dataset
```

### Train the Models

```powershell
python -m ml_experiments.train_models
```

### Evaluate the Models

```powershell
python -m ml_experiments.evaluate_models
```

This compares models using validation data, selects the best model, retrains it and evaluates it on the final testing data.

### Generate Prediction Test Cases

```powershell
python -m ml_experiments.test_cases
```

### Use the Predictor

The `AcademicPerformancePredictor` class in `predictor.py` can be imported into a Python module for individual SEE predictions.

## 12. Limitations and Future Work

1. The dataset is synthetic and does not represent actual engineering-college student records.
2. Model performance must be evaluated again using real and authorized academic records.
3. The selected model may perform differently on real student data.
4. Subject identifiers and credits need verification against the actual institution's curriculum.
5. Official VTU grading and passing rules must be verified separately before calculating grade points and SGPA.
6. Further evaluation using additional real student records is necessary.
7. The model is not currently connected to the live Smart Campus application.

**Important:** ML predictions are experimental. They must not be treated as official academic results or used for student decisions without proper validation and institutional approval.