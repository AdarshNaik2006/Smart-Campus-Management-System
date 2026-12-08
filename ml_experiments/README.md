# ML Experiments: Student Academic Performance Prediction

This module is intentionally kept separate from the main Smart Campus Management System until a trained model is validated and approved for production integration.

## Objective
Predict a student's final numerical grade (`G3`, range 0–20) as a regression task using the **UCI Student Performance Dataset**.

## Dataset Placement
Download the UCI Student Performance Dataset (`student-mat.csv` or `student-por.csv`, semicolon-separated `;`) from the UCI Machine Learning Repository and place it at:

```text
ml_experiments/data/student-mat.csv
```

(Or pass `--csv path/to/your_file.csv` to any script.)

## Five Models Compared
1. Linear Regression (`LinearRegression`)
2. Decision Tree Regressor (`DecisionTreeRegressor`)
3. Random Forest Regressor (`RandomForestRegressor`)
4. Support Vector Regression (`SVR` with feature scaling)
5. K-Nearest Neighbors Regressor (`KNeighborsRegressor` with feature scaling)

## Data Leakage & Two-Experiment Design
`G1` (Period 1 grade) and `G2` (Period 2 grade) are strongly correlated with `G3` (Final grade).
To prevent misleading conclusions, `train_models.py` and `evaluate_models.py` run **two separate experiments**:

1. **Experiment A (`with_g1_g2`)**: Includes `G1` and `G2` as predictors.
   - Represents **late-term / post-internal forecasting** when earlier term grades are already available.
2. **Experiment B (`without_g1_g2`)**: Excludes `G1` and `G2`.
   - Represents **genuine early-semester prediction** using only demographic, study-time, attendance (`absences`), and background features prior to exam scores.

## Limitations (Important)
- The UCI Student Performance Dataset comes from **Portuguese secondary-school students**, not engineering-college students.
- Features such as `school`, `Mjob`, `Fjob`, and `G1/G2/G3` (0–20 scale) differ from university engineering grading systems.
- **This model is NOT validated for engineering college students**, and ML predictions are NOT activated inside the main Smart Campus application. The main application uses transparent, configurable **rule-based academic alerts** instead.

## Running the Experiments
From `smart-campus-management-system/`:
```bash
python -m ml_experiments.inspect_dataset --csv ml_experiments/data/student-mat.csv
python -m ml_experiments.train_models --csv ml_experiments/data/student-mat.csv
python -m ml_experiments.evaluate_models --csv ml_experiments/data/student-mat.csv
python -m ml_experiments.test_cases --csv ml_experiments/data/student-mat.csv
```
