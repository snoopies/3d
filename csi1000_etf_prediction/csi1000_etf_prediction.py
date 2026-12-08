from __future__ import annotations

import argparse
import json
import math
import os
import random
import time
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

TICKER = "512100.SS"
FUND_NAME = "China Southern CSI 1000 ETF"
TARGETS = ["target_high", "target_low"]
BASELINES = ["persistence", "rolling_20"]
MODEL_TYPES = ["lightgbm", "lstm", "tcn"]


def download_sina_recent(ticker: str) -> pd.DataFrame:
    import requests

    symbol = ("sh" if ticker.endswith(".SS") else "sz") + ticker.split(".")[0]
    response = requests.get(
        "https://quotes.sina.cn/cn/api/json_v2.php/CN_MarketDataService.getKLineData",
        params={"symbol": symbol, "scale": "240", "ma": "no", "datalen": "1023"},
        headers={"User-Agent": "Mozilla/5.0"},
        timeout=30,
    )
    response.raise_for_status()
    rows = response.json()
    if not rows:
        raise RuntimeError(f"No Sina market data returned for {ticker}")
    recent = pd.DataFrame(rows).rename(columns={"day": "Date", "open": "Open", "high": "High", "low": "Low", "close": "Close", "volume": "Volume"})
    recent["Date"] = pd.to_datetime(recent["Date"])
    for column in ("Open", "High", "Low", "Close", "Volume"):
        recent[column] = pd.to_numeric(recent[column])
    return recent[["Date", "Open", "High", "Low", "Close", "Volume"]]


def merge_recent_prices(raw: pd.DataFrame, recent: pd.DataFrame) -> pd.DataFrame:
    raw = raw.set_index("Date")
    recent = recent.set_index("Date")
    adjustment = (raw["Adj Close"] / raw["Close"]).reindex(raw.index.union(recent.index)).ffill().bfill()
    raw = raw.reindex(raw.index.union(recent.index))
    raw.loc[recent.index, ["Open", "High", "Low", "Close", "Volume"]] = recent
    raw["Adj Close"] = raw["Close"] * adjustment
    for column in ("Dividends", "Stock Splits"):
        if column in raw:
            raw[column] = raw[column].fillna(0)
    return raw.reset_index()


def download_market_data(ticker: str, destination: Path) -> None:
    import yfinance as yf

    raw = yf.download(
        ticker, period="max", auto_adjust=False, actions=True, progress=False
    )
    if raw.empty:
        raise RuntimeError(f"No market data returned for {ticker}")
    if isinstance(raw.columns, pd.MultiIndex):
        raw.columns = raw.columns.get_level_values(0)
    raw = raw.reset_index()
    raw["Date"] = pd.to_datetime(raw["Date"]).dt.tz_localize(None)
    recent = download_sina_recent(ticker)
    raw = merge_recent_prices(raw, recent)
    destination.parent.mkdir(parents=True, exist_ok=True)
    raw.to_csv(destination, index=False, date_format="%Y-%m-%d")
    print(f"Saved {len(raw)} rows through {raw['Date'].max().date()} to {destination}", flush=True)


def load_market_data(path: Path) -> pd.DataFrame:
    data = pd.read_csv(path, parse_dates=["Date"])
    required = ["Date", "Open", "High", "Low", "Close", "Adj Close", "Volume"]
    missing = set(required) - set(data.columns)
    if missing:
        raise ValueError(f"Missing market-data columns: {sorted(missing)}")
    data = data.sort_values("Date").reset_index(drop=True)
    if data["Date"].duplicated().any():
        raise ValueError("Duplicate trading dates")
    if data[required].isna().any().any():
        raise ValueError("Missing OHLCV values")
    numeric = required[1:]
    if (data[numeric] < 0).any().any() or (data[["Open", "High", "Low", "Close", "Adj Close"]] <= 0).any().any():
        raise ValueError("Prices must be positive and volume non-negative")
    tolerance = 1e-8
    if (data["High"] + tolerance < data[["Open", "Close", "Low"]].max(axis=1)).any():
        raise ValueError("High is below another OHLC price")
    if (data["Low"] - tolerance > data[["Open", "Close", "High"]].min(axis=1)).any():
        raise ValueError("Low is above another OHLC price")
    return data


def build_frame(data: pd.DataFrame) -> tuple[pd.DataFrame, list[str]]:
    adjustment = data["Adj Close"] / data["Close"]
    open_ = data["Open"] * adjustment
    high = data["High"] * adjustment
    low = data["Low"] * adjustment
    close = data["Adj Close"].astype(float)
    volume = data["Volume"].astype(float)
    previous_close = close.shift(1)
    returns = close.pct_change(fill_method=None)
    current_high = high / previous_close - 1
    current_low = low / previous_close - 1
    amplitude = current_high - current_low

    frame = pd.DataFrame(index=data.index)
    frame["Date"] = data["Date"]
    frame["TargetDate"] = data["Date"].shift(-1)
    frame["RawClose"] = data["Close"].astype(float)
    frame["AdjustedClose"] = close
    frame["return_1"] = returns
    for period in (2, 5, 10, 20):
        frame[f"return_{period}"] = close.pct_change(period, fill_method=None)
    frame["gap"] = open_ / previous_close - 1
    frame["intraday"] = close / open_ - 1
    frame["high_excursion"] = current_high
    frame["low_excursion"] = current_low
    frame["amplitude"] = amplitude
    true_range = pd.concat(
        [high - low, (high - previous_close).abs(), (low - previous_close).abs()],
        axis=1,
    ).max(axis=1)
    frame["true_range"] = true_range / previous_close

    for period in (5, 10, 20, 60):
        frame[f"volatility_{period}"] = returns.rolling(period).std()
        frame[f"amplitude_mean_{period}"] = amplitude.rolling(period).mean()
        frame[f"high_mean_{period}"] = current_high.rolling(period).mean()
        frame[f"low_mean_{period}"] = current_low.rolling(period).mean()
        frame[f"atr_{period}"] = (true_range / previous_close).rolling(period).mean()
        frame[f"ma_ratio_{period}"] = close / close.rolling(period).mean() - 1
        frame[f"volume_ratio_{period}"] = volume / volume.rolling(period).mean() - 1

    log_volume = np.log1p(volume)
    frame["volume_change_1"] = log_volume.diff()
    frame["volume_change_5"] = log_volume.diff(5)
    delta = close.diff()
    average_gain = delta.clip(lower=0).rolling(14).mean()
    average_loss = (-delta.clip(upper=0)).rolling(14).mean()
    frame["rsi_14"] = average_gain / (average_gain + average_loss)
    day_of_week = data["Date"].dt.day_of_week
    frame["weekday_sin"] = np.sin(2 * np.pi * day_of_week / 5)
    frame["weekday_cos"] = np.cos(2 * np.pi * day_of_week / 5)

    frame["target_high"] = high.shift(-1) / close - 1
    frame["target_low"] = low.shift(-1) / close - 1
    feature_columns = [
        column
        for column in frame.columns
        if column not in {"Date", "TargetDate", "RawClose", "AdjustedClose", *TARGETS}
    ]
    frame[feature_columns] = frame[feature_columns].replace([np.inf, -np.inf], np.nan)
    frame = frame.dropna(subset=feature_columns).reset_index(drop=True)
    if len(frame) < 400:
        raise ValueError("At least 400 usable rows are required")
    if not frame[TARGETS].iloc[-1].isna().all() or frame[TARGETS].iloc[:-1].isna().any().any():
        raise ValueError("Only the latest row may have an unknown target")
    return frame, feature_columns


def fold_positions(n: int, fold: int, folds: int, test_size: int, val_size: int, window: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    block_size = math.ceil(test_size / folds)
    test_start = n - test_size + fold * block_size
    test_end = min(test_start + block_size, n)
    val_start = test_start - val_size
    first = window - 1
    if val_start <= first or test_start >= test_end:
        raise ValueError("Not enough rows for the requested folds")
    return (
        np.arange(first, val_start),
        np.arange(val_start, test_start),
        np.arange(test_start, test_end),
    )


def model_targets(high_low: np.ndarray) -> np.ndarray:
    high = high_low[:, 0]
    low = high_low[:, 1]
    return np.column_stack(
        [(high + low) / 2, np.log(np.maximum(high - low, 1e-6))]
    ).astype(np.float32)


def restore_high_low(prediction: np.ndarray) -> np.ndarray:
    midpoint = prediction[:, 0]
    amplitude = np.exp(np.clip(prediction[:, 1], np.log(1e-6), 0.0))
    return np.column_stack([midpoint + amplitude / 2, midpoint - amplitude / 2])


def enforce_order(high_low: np.ndarray) -> np.ndarray:
    return np.column_stack(
        [np.maximum(high_low[:, 0], high_low[:, 1]), np.minimum(high_low[:, 0], high_low[:, 1])]
    )


def baseline_predictions(name: str, frame: pd.DataFrame, positions: np.ndarray) -> np.ndarray:
    if name == "persistence":
        columns = ["high_excursion", "low_excursion"]
    elif name == "rolling_20":
        columns = ["high_mean_20", "low_mean_20"]
    else:
        raise ValueError(name)
    return enforce_order(frame.iloc[positions][columns].to_numpy(dtype=float))


def fit_lightgbm(
    x: np.ndarray,
    y: np.ndarray,
    train_positions: np.ndarray,
    val_positions: np.ndarray,
    seed: int,
    num_boost_round: int | list[int] = 500,
) -> dict:
    import lightgbm as lgb

    transformed = model_targets(y)
    boosters = []
    rounds = num_boost_round if isinstance(num_boost_round, list) else [num_boost_round] * 2
    for output in range(2):
        train_set = lgb.Dataset(x[train_positions], label=transformed[train_positions, output])
        valid_sets = []
        callbacks = [lgb.log_evaluation(0)]
        if len(val_positions):
            valid_sets.append(lgb.Dataset(x[val_positions], label=transformed[val_positions, output], reference=train_set))
            callbacks.append(lgb.early_stopping(40, verbose=False))
        params = {
            "objective": "regression",
            "learning_rate": 0.03,
            "num_leaves": 31,
            "max_depth": -1,
            "min_data_in_leaf": 30,
            "feature_fraction": 0.85,
            "bagging_fraction": 0.85,
            "bagging_freq": 1,
            "lambda_l2": 2.0,
            "verbosity": -1,
            "deterministic": True,
            "seed": seed + output,
            "num_threads": max(1, min(4, os.cpu_count() or 1)),
        }
        booster = lgb.train(
            params,
            train_set,
            num_boost_round=rounds[output],
            valid_sets=valid_sets,
            callbacks=callbacks,
        )
        boosters.append(booster)
    return {
        "kind": "lightgbm",
        "boosters": boosters,
        "best_iterations": [max(1, booster.best_iteration or rounds[i]) for i, booster in enumerate(boosters)],
    }


def predict_lightgbm(model: dict, x: np.ndarray, positions: np.ndarray) -> np.ndarray:
    prediction = np.column_stack(
        [booster.predict(x[positions], num_iteration=booster.best_iteration or None) for booster in model["boosters"]]
    )
    return restore_high_low(prediction)


def build_neural_network(kind: str, input_size: int, seed: int):
    import torch
    from torch import nn

    torch.manual_seed(seed)

    class CausalBlock(nn.Module):
        def __init__(self, channels: int, dilation: int):
            super().__init__()
            self.left_padding = 2 * dilation
            self.conv1 = nn.Conv1d(channels, channels, 3, dilation=dilation)
            self.conv2 = nn.Conv1d(channels, channels, 3, dilation=dilation)
            self.dropout = nn.Dropout(0.1)

        def forward(self, inputs):
            residual = inputs
            outputs = self.dropout(torch.nn.functional.gelu(self.conv1(torch.nn.functional.pad(inputs, (self.left_padding, 0)))))
            outputs = self.dropout(torch.nn.functional.gelu(self.conv2(torch.nn.functional.pad(outputs, (self.left_padding, 0)))))
            return torch.nn.functional.gelu(outputs + residual)

    class TCN(nn.Module):
        def __init__(self):
            super().__init__()
            self.input_projection = nn.Conv1d(input_size, 64, 1)
            self.blocks = nn.Sequential(*[CausalBlock(64, dilation) for dilation in (1, 2, 4, 8)])
            self.head = nn.Sequential(nn.LayerNorm(64), nn.Linear(64, 2))

        def forward(self, inputs):
            outputs = inputs.transpose(1, 2)
            outputs = self.blocks(self.input_projection(outputs))
            return self.head(outputs[:, :, -1])

    class LSTM(nn.Module):
        def __init__(self):
            super().__init__()
            self.lstm = nn.LSTM(input_size, 64, num_layers=2, batch_first=True, dropout=0.1)
            self.head = nn.Linear(64, 2)

        def forward(self, inputs):
            outputs, _ = self.lstm(inputs)
            return self.head(outputs[:, -1])

    return TCN() if kind == "tcn" else LSTM()


def sequence_dataset(x: np.ndarray, y: np.ndarray, positions: np.ndarray, window: int):
    import torch
    from torch.utils.data import Dataset

    class SequenceDataset(Dataset):
        def __len__(self):
            return len(positions)

        def __getitem__(self, item):
            position = int(positions[item])
            sequence = torch.from_numpy(x[position - window + 1 : position + 1])
            target = torch.from_numpy(y[position])
            return sequence, target

    return SequenceDataset()


def fit_neural_network(
    kind: str,
    x: np.ndarray,
    y: np.ndarray,
    train_positions: np.ndarray,
    val_positions: np.ndarray,
    window: int,
    epochs: int,
    seed: int,
    device_name: str,
    batch_size: int = 64,
    patience: int = 10,
) -> tuple[dict, list[dict]]:
    import torch
    from torch.utils.data import DataLoader

    device = torch.device(device_name)
    x_mean = x[train_positions].mean(axis=0)
    x_std = np.maximum(x[train_positions].std(axis=0), 1e-6)
    scaled_x = ((x - x_mean) / x_std).astype(np.float32)
    transformed = model_targets(y)
    y_mean = transformed[train_positions].mean(axis=0)
    y_std = np.maximum(transformed[train_positions].std(axis=0), 1e-6)
    scaled_y = ((transformed - y_mean) / y_std).astype(np.float32)

    generator = torch.Generator().manual_seed(seed)
    train_loader = DataLoader(
        sequence_dataset(scaled_x, scaled_y, train_positions, window),
        batch_size=batch_size,
        shuffle=True,
        generator=generator,
        num_workers=0,
        pin_memory=device.type == "cuda",
    )
    val_loader = DataLoader(
        sequence_dataset(scaled_x, scaled_y, val_positions, window),
        batch_size=batch_size,
        shuffle=False,
        num_workers=0,
    ) if len(val_positions) else None
    model = build_neural_network(kind, x.shape[1], seed).to(device)
    optimizer = torch.optim.AdamW(model.parameters(), lr=1e-3, weight_decay=1e-4)
    use_amp = device.type == "cuda"
    scaler = torch.amp.GradScaler(device.type, enabled=use_amp)
    history = []
    best_loss = float("inf")
    best_epoch = epochs
    best_state = None
    stale_epochs = 0

    def evaluate() -> float:
        model.eval()
        total_loss = 0.0
        count = 0
        with torch.no_grad():
            for sequences, targets in val_loader:
                sequences = sequences.to(device, non_blocking=True)
                targets = targets.to(device, non_blocking=True)
                with torch.autocast(device_type=device.type, enabled=use_amp):
                    loss = torch.nn.functional.mse_loss(model(sequences), targets)
                total_loss += float(loss) * len(targets)
                count += len(targets)
        return total_loss / count

    for epoch in range(1, epochs + 1):
        model.train()
        train_loss = 0.0
        train_count = 0
        for sequences, targets in train_loader:
            sequences = sequences.to(device, non_blocking=True)
            targets = targets.to(device, non_blocking=True)
            optimizer.zero_grad(set_to_none=True)
            with torch.autocast(device_type=device.type, enabled=use_amp):
                loss = torch.nn.functional.mse_loss(model(sequences), targets)
            scaler.scale(loss).backward()
            scaler.unscale_(optimizer)
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            scaler.step(optimizer)
            scaler.update()
            train_loss += float(loss) * len(targets)
            train_count += len(targets)
        val_loss = evaluate() if val_loader is not None else train_loss / train_count
        history.append({"epoch": epoch, "train_loss": train_loss / train_count, "val_loss": val_loss})
        if val_loader is None:
            best_epoch = epoch
        elif val_loss < best_loss - 1e-5:
            best_loss = val_loss
            best_epoch = epoch
            best_state = {key: value.detach().cpu().clone() for key, value in model.state_dict().items()}
            stale_epochs = 0
        else:
            stale_epochs += 1
        if val_loader is not None and stale_epochs >= patience:
            break
    if val_loader is not None and best_state is not None:
        model.load_state_dict(best_state)
    fitted = {
        "kind": kind,
        "network": model,
        "x_mean": x_mean,
        "x_std": x_std,
        "y_mean": y_mean,
        "y_std": y_std,
        "window": window,
        "best_epoch": best_epoch,
    }
    return fitted, history


def predict_neural_network(model: dict, x: np.ndarray, positions: np.ndarray, device_name: str, batch_size: int = 256) -> np.ndarray:
    import torch
    from torch.utils.data import DataLoader

    device = torch.device(device_name)
    scaled_x = ((x - model["x_mean"]) / model["x_std"]).astype(np.float32)
    dummy_y = np.zeros((len(x), 2), dtype=np.float32)
    loader = DataLoader(
        sequence_dataset(scaled_x, dummy_y, positions, model["window"]),
        batch_size=batch_size,
        shuffle=False,
        num_workers=0,
    )
    predictions = []
    model["network"].eval()
    with torch.no_grad():
        for sequences, _ in loader:
            sequences = sequences.to(device)
            outputs = model["network"](sequences).float().cpu().numpy()
            predictions.append(outputs)
    scaled_prediction = np.concatenate(predictions)
    prediction = scaled_prediction * model["y_std"] + model["y_mean"]
    return restore_high_low(prediction)


def fit_model(kind: str, x: np.ndarray, y: np.ndarray, train: np.ndarray, val: np.ndarray, window: int, epochs: int, seed: int, device: str, boost_rounds: int | list[int] = 500) -> tuple[dict, list[dict]]:
    if kind == "lightgbm":
        return fit_lightgbm(x, y, train, val, seed, boost_rounds), []
    return fit_neural_network(kind, x, y, train, val, window, epochs, seed, device)


def predict_model(model: dict, x: np.ndarray, positions: np.ndarray, device: str) -> np.ndarray:
    if model["kind"] == "lightgbm":
        return predict_lightgbm(model, x, positions)
    return predict_neural_network(model, x, positions, device)


def residual_intervals(actual: np.ndarray, predicted: np.ndarray, coverage: float = 0.8) -> np.ndarray:
    residuals = np.abs(actual - predicted)
    quantile = min(1.0, coverage * (len(actual) + 1) / len(actual))
    return np.quantile(residuals, quantile, axis=0, method="higher")


def prediction_records(frame: pd.DataFrame, positions: np.ndarray, name: str, predicted: np.ndarray, interval: np.ndarray, fold: int | str) -> pd.DataFrame:
    rows = frame.iloc[positions]
    actual = rows[TARGETS].to_numpy(dtype=float)
    base = rows["AdjustedClose"].to_numpy(dtype=float)
    result = pd.DataFrame({
        "Date": rows["TargetDate"].dt.strftime("%Y-%m-%d").to_numpy(),
        "Fold": fold,
        "Model": name,
        "ActualHighReturn": actual[:, 0],
        "ActualLowReturn": actual[:, 1],
        "PredHighReturn": predicted[:, 0],
        "PredLowReturn": predicted[:, 1],
        "High80LowerReturn": predicted[:, 0] - interval[0],
        "High80UpperReturn": predicted[:, 0] + interval[0],
        "Low80LowerReturn": predicted[:, 1] - interval[1],
        "Low80UpperReturn": predicted[:, 1] + interval[1],
    })
    result["ActualAmplitudePct"] = (actual[:, 0] - actual[:, 1]) * 100
    result["PredAmplitudePct"] = (predicted[:, 0] - predicted[:, 1]) * 100
    result["ActualHighPriceAdjusted"] = base * (1 + actual[:, 0])
    result["ActualLowPriceAdjusted"] = base * (1 + actual[:, 1])
    result["PredHighPriceAdjusted"] = base * (1 + predicted[:, 0])
    result["PredLowPriceAdjusted"] = base * (1 + predicted[:, 1])
    return result


def metrics(records: pd.DataFrame) -> dict:
    actual_high = records["ActualHighReturn"].to_numpy()
    actual_low = records["ActualLowReturn"].to_numpy()
    predicted_high = records["PredHighReturn"].to_numpy()
    predicted_low = records["PredLowReturn"].to_numpy()
    actual_amplitude = actual_high - actual_low
    predicted_amplitude = predicted_high - predicted_low
    high_coverage = np.mean((actual_high >= records["High80LowerReturn"]) & (actual_high <= records["High80UpperReturn"]))
    low_coverage = np.mean((actual_low >= records["Low80LowerReturn"]) & (actual_low <= records["Low80UpperReturn"]))
    result = {"rows": len(records)}
    for name, actual, predicted in (("high", actual_high, predicted_high), ("low", actual_low, predicted_low), ("amplitude", actual_amplitude, predicted_amplitude)):
        error = predicted - actual
        result[f"{name}_mae_pct"] = float(np.mean(np.abs(error)) * 100)
        result[f"{name}_rmse_pct"] = float(np.sqrt(np.mean(error**2)) * 100)
    result["high_80_coverage"] = float(high_coverage)
    result["low_80_coverage"] = float(low_coverage)
    result["score"] = float(np.mean([result["high_mae_pct"], result["low_mae_pct"], result["amplitude_mae_pct"]]))
    return result


def save_trained_model(model: dict, directory: Path, feature_columns: list[str]) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    kind = model["kind"]
    if kind == "lightgbm":
        for name, booster in zip(("midpoint", "log_amplitude"), model["boosters"]):
            booster.save_model(str(directory / f"{name}.txt"))
        metadata = {"kind": kind, "feature_columns": feature_columns, "best_iterations": model["best_iterations"]}
        (directory / "metadata.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    else:
        import torch

        payload = {key: value for key, value in model.items() if key != "network"}
        payload["state_dict"] = {key: value.cpu() for key, value in model["network"].state_dict().items()}
        payload["input_size"] = len(feature_columns)
        payload["feature_columns"] = feature_columns
        torch.save(payload, directory / "model.pt")


def plot_leaderboard(leaderboard: pd.DataFrame, destination: Path) -> None:
    ordered = leaderboard.sort_values("score")
    x = np.arange(len(ordered))
    width = 0.25
    fig, axis = plt.subplots(figsize=(10, 5))
    for offset, column, label in ((-width, "high_mae_pct", "High"), (0, "low_mae_pct", "Low"), (width, "amplitude_mae_pct", "Amplitude")):
        axis.bar(x + offset, ordered[column], width, label=label)
    axis.set_xticks(x, ordered["Model"])
    axis.set_ylabel("Out-of-sample MAE (percentage points; lower is better)")
    axis.set_title("CSI 1000 ETF next-day prediction: rolling test comparison")
    axis.legend()
    axis.grid(axis="y", alpha=0.25)
    fig.tight_layout()
    fig.savefig(destination, dpi=160)
    plt.close(fig)


def json_default(value):
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.floating,)):
        return float(value)
    if isinstance(value, (pd.Timestamp,)):
        return value.isoformat()
    if isinstance(value, np.ndarray):
        return value.tolist()
    raise TypeError(type(value).__name__)


def adjusted_returns_to_raw_prices(raw_close: float, returns: np.ndarray, current_factor: float, next_factor: float) -> np.ndarray:
    if current_factor <= 0 or next_factor <= 0:
        raise ValueError("Adjustment factors must be positive")
    return raw_close * (1 + np.asarray(returns)) * current_factor / next_factor


def choose_device() -> str:
    import torch

    return "cuda" if torch.cuda.is_available() else "cpu"


def run(args: argparse.Namespace) -> None:
    started = time.time()
    seed = args.seed
    random.seed(seed)
    np.random.seed(seed)
    data_path = Path(args.data)
    output = Path(args.output)
    output.mkdir(parents=True, exist_ok=True)
    if args.download:
        download_market_data(args.ticker, data_path)
    data = load_market_data(data_path)
    frame, feature_columns = build_frame(data)
    labelled = frame.iloc[:-1].reset_index(drop=True)
    x = frame[feature_columns].to_numpy(dtype=np.float32)
    y = labelled[TARGETS].to_numpy(dtype=np.float32)
    n = len(labelled)
    requested_models = args.models.split(",")
    needs_torch = any(name in {"lstm", "tcn"} for name in requested_models)
    device = choose_device() if args.device == "auto" and needs_torch else ("cpu" if args.device == "auto" else args.device)
    invalid = set(requested_models) - set(MODEL_TYPES)
    if invalid:
        raise ValueError(f"Unknown models: {sorted(invalid)}")
    names = BASELINES + requested_models
    print(f"Data: {data['Date'].min().date()}..{data['Date'].max().date()}, labelled={n}, features={len(feature_columns)}, device={device}", flush=True)

    all_records = []
    fold_metrics = []
    histories = []
    for fold in range(args.folds):
        train, val, test = fold_positions(n, fold, args.folds, args.test_size, args.val_size, args.window)
        early_stop = val[: len(val) // 2]
        calibration = val[len(val) // 2 :]
        print(f"Fold {fold + 1}/{args.folds}: train={len(train)}, early_stop={len(early_stop)}, calibration={len(calibration)}, test={len(test)}", flush=True)
        for name in names:
            model_started = time.time()
            if name in BASELINES:
                calibration_prediction = baseline_predictions(name, frame, calibration)
                test_prediction = baseline_predictions(name, frame, test)
            else:
                fitted, history = fit_model(name, x, y, train, early_stop, args.window, args.epochs, seed + fold, device)
                calibration_prediction = predict_model(fitted, x, calibration, device)
                test_prediction = predict_model(fitted, x, test, device)
                for entry in history:
                    histories.append({"fold": fold + 1, "model": name, "phase": "evaluation", **entry})
            interval = residual_intervals(y[calibration], calibration_prediction)
            records = prediction_records(labelled, test, name, test_prediction, interval, fold + 1)
            all_records.append(records)
            fold_metrics.append({"fold": fold + 1, "model": name, **metrics(records)})
            print(f"  {name}: score={fold_metrics[-1]['score']:.4f}, seconds={time.time() - model_started:.1f}", flush=True)

    test_predictions = pd.concat(all_records, ignore_index=True)
    test_predictions.to_csv(output / "test_predictions.csv", index=False)
    pd.DataFrame(fold_metrics).to_csv(output / "fold_metrics.csv", index=False)
    leaderboard_rows = [{"Model": name, **metrics(group)} for name, group in test_predictions.groupby("Model", sort=False)]
    leaderboard = pd.DataFrame(leaderboard_rows).sort_values("score").reset_index(drop=True)
    leaderboard.insert(0, "Rank", np.arange(1, len(leaderboard) + 1))
    leaderboard.to_csv(output / "leaderboard.csv", index=False)
    plot_leaderboard(leaderboard, output / "model_comparison.png")
    best_model = leaderboard.iloc[0]["Model"]

    val_start = n - args.val_size
    final_train = np.arange(args.window - 1, val_start)
    final_val = np.arange(val_start, n)
    final_early_stop = final_val[: len(final_val) // 2]
    final_calibration = final_val[len(final_val) // 2 :]
    final_all = np.arange(args.window - 1, n)
    latest_position = np.array([n])
    raw_close = float(frame["RawClose"].iloc[-1])
    current_adjustment = float(frame["AdjustedClose"].iloc[-1] / raw_close)
    next_adjustment = current_adjustment
    latest_rows = []
    for name in names:
        print(f"Final fit: {name}", flush=True)
        if name in BASELINES:
            calibration_prediction = baseline_predictions(name, frame, final_calibration)
            latest_prediction = baseline_predictions(name, frame, latest_position)
        else:
            fitted, history = fit_model(name, x, y, final_train, final_early_stop, args.window, args.epochs, seed + 100, device)
            calibration_prediction = predict_model(fitted, x, final_calibration, device)
            for entry in history:
                histories.append({"fold": "final", "model": name, "phase": "validation", **entry})
            if name == "lightgbm":
                rounds = fitted["best_iterations"]
                fitted, _ = fit_model(name, x, y, final_all, np.array([], dtype=int), args.window, args.epochs, seed + 200, device, rounds)
            else:
                best_epochs = fitted["best_epoch"]
                fitted, history = fit_model(name, x, y, final_all, np.array([], dtype=int), args.window, best_epochs, seed + 200, device)
                for entry in history:
                    histories.append({"fold": "final", "model": name, "phase": "refit", **entry})
            save_trained_model(fitted, output / "models" / name, feature_columns)
            latest_prediction = predict_model(fitted, x, latest_position, device)
        interval = residual_intervals(y[final_calibration], calibration_prediction)
        high, low = latest_prediction[0]
        prices = adjusted_returns_to_raw_prices(
            raw_close,
            np.array([high, low, high - interval[0], high + interval[0], low - interval[1], low + interval[1]]),
            current_adjustment,
            next_adjustment,
        )
        latest_rows.append({
            "AsOfDate": frame["Date"].iloc[-1].strftime("%Y-%m-%d"),
            "ForecastFor": "next trading day",
            "Model": name,
            "Selected": name == best_model,
            "PreviousClose": raw_close,
            "PredictedHigh": prices[0],
            "PredictedLow": prices[1],
            "PredictedAmplitudePct": (high - low) * 100,
            "PredictedHighReturnPct": high * 100,
            "PredictedLowReturnPct": low * 100,
            "High80Lower": prices[2],
            "High80Upper": prices[3],
            "Low80Lower": prices[4],
            "Low80Upper": prices[5],
            "CurrentAdjustmentFactor": current_adjustment,
            "AssumedNextAdjustmentFactor": next_adjustment,
            "RawPriceAssumption": "next-day adjustment factor equals current factor; no new corporate action",
        })
    latest = pd.DataFrame(latest_rows)
    latest.to_csv(output / "latest_predictions.csv", index=False)
    if histories:
        pd.DataFrame(histories).to_csv(output / "training_history.csv", index=False)
    summary = {
        "ticker": args.ticker,
        "fund_name": FUND_NAME,
        "data_sources": "Yahoo Finance adjustments; Sina Finance OHLCV for the latest 1023 sessions",
        "raw_price_assumption": "No new corporate action on the forecast day; adjusted returns are always reported alongside prices",
        "data_start": data["Date"].min(),
        "data_end": data["Date"].max(),
        "raw_rows": len(data),
        "labelled_rows": n,
        "feature_count": len(feature_columns),
        "sequence_window": args.window,
        "folds": args.folds,
        "test_size": args.test_size,
        "validation_size": args.val_size,
        "device": device,
        "best_model": best_model,
        "selected_prediction": latest.loc[latest["Selected"]].iloc[0].to_dict(),
        "runtime_seconds": time.time() - started,
    }
    (output / "summary.json").write_text(json.dumps(summary, indent=2, default=json_default), encoding="utf-8")
    print("\nOut-of-sample leaderboard:\n" + leaderboard.to_string(index=False), flush=True)
    print("\nLatest predictions:\n" + latest.to_string(index=False), flush=True)
    print(f"\nOutputs saved to {output}", flush=True)


def parse_args() -> argparse.Namespace:
    on_kaggle = Path("/kaggle").exists()
    if on_kaggle:
        input_files = list(Path("/kaggle/input").rglob("512100_SS.csv"))
        if len(input_files) != 1:
            raise FileNotFoundError(f"Expected one mounted 512100_SS.csv, found: {input_files}")
        default_data = str(input_files[0])
    else:
        default_data = "data/512100_SS.csv"
    default_output = "/kaggle/working/output" if on_kaggle else "outputs/csi1000_etf_prediction"
    parser = argparse.ArgumentParser(description="Train and compare next-day high/low models for a CSI 1000 ETF")
    parser.add_argument("--data", default=default_data)
    parser.add_argument("--output", default=default_output)
    parser.add_argument("--ticker", default=TICKER)
    parser.add_argument("--download", action="store_true")
    parser.add_argument("--models", default=",".join(MODEL_TYPES))
    parser.add_argument("--window", type=int, default=60)
    parser.add_argument("--folds", type=int, default=3)
    parser.add_argument("--test-size", type=int, default=252)
    parser.add_argument("--val-size", type=int, default=126)
    parser.add_argument("--epochs", type=int, default=60)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--device", choices=["auto", "cpu", "cuda"], default="auto")
    return parser.parse_args()


if __name__ == "__main__":
    run(parse_args())
