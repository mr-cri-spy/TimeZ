---
name: timez-calibration-evidence
description: Capture forecast-linked actuals and interpret TimeZ calibration and evidence-completeness metrics responsibly.
---

# TimeZ Calibration and Evidence

## Record outcomes correctly

1. Use the forecast_id returned by estimate_project or schedule_project.
2. Attach every task's observed effort to that exact forecast_id when calling record_execution_actual.
3. Include a concise evidence_ref such as a commit, PR, issue, or approved time-log reference where available.
4. Add short context notes only when useful; never include secrets or personal data.
5. Do not attach actuals to a forecast based only on a matching task name. Forecast identity matters.

## Interpret calibration

- calibration_report aggregates only forecast-linked task outcomes across forecast versions.
- Legacy unlinked actuals are excluded to avoid falsely matching them to the latest forecast.
- Mean absolute percentage error describes magnitude of forecast error; signed error describes over/under-estimation bias.
- Interval coverage reports the share of actuals inside the task-level approximate 90% interval.
- Calibration bins are exploratory and are only shown after at least eight linked samples.
- Evidence completeness measures metadata presence (forecast link, evidence reference, notes); it does not prove evidence truth or quality.

## Limits

Synthetic benchmarks validate metric calculations only. They are not proof of real-world accuracy. Do not retrain, retune, or claim predictive learning from small samples. Any estimator change requires representative real outcomes, a held-out evaluation, and regression tests.
