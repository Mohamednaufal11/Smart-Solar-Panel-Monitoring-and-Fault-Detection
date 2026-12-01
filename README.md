# Solar Power Plant Digital Twin

A PySide6 desktop demonstration for monitoring a simulated 100-panel solar plant. The live telemetry, plant history, and previous-month archive are synthetic demo data; weather data is fetched from Open-Meteo when the service is reachable.

## Features

- Live start, pause, reset, and speed controls shared across the dashboard.
- A 2D 10 × 10 solar array with per-panel readings and condition indicators.
- Live monitoring, fault screening, and maintenance workflows.
- Power prediction and model evaluation using Random Forest, FEWRF, and Isolation Forest.
- A separate previous-month archive with historical analysis and derived maintenance assessments.
- Weather lookup, forecast cards, and temperature charts.
- Live and historical financial summaries using editable demonstration assumptions.

## Run on Windows

1. Install Python 3.11 or 3.12 and make sure the Python launcher (`py`) is available.
2. Double-click `run_windows.bat`; it creates a local virtual environment, installs dependencies, and starts the app.
3. Or run these commands from the project folder:

   ```powershell
   py -3.11 -m venv .venv
   .venv\Scripts\python.exe -m pip install -r requirements.txt
   .venv\Scripts\python.exe main.py
   ```

The app creates its SQLite database and generated files locally as needed. Training runs in a background worker. Until trained models are available, predictions use the app's engineering estimate.

## Project contents

- `main.py`: desktop application and UI.
- `machine_learning/`: data generation, historical archive, prediction training, and fault assessment.
- `simulation/`: shared plant simulation state.
- `weather/`: Open-Meteo request and city lookup helpers.
- `data/`: included synthetic panel history and completed-month archive.
- `models/`: trained model artifacts and evaluation metadata.
- `database/`: SQLite schema and persistence code; the local database file is created on launch.

The `.joblib` model files are stored with Git LFS because two exceed GitHub's 100 MiB regular Git file limit. Install Git LFS before cloning if you need the saved model artifacts (`git lfs install`). The application can still run its engineering-estimate fallback when trained models are unavailable.

## Data and limitations

All plant readings, panel history, fault flags, and financial results are synthetic demonstrations, not physical telemetry, maintenance work orders, or financial records. Historical maintenance rows are assessments derived from archived readings. Weather values are live only when the Open-Meteo service responds successfully. Tariff and operating-cost values are editable assumptions.
