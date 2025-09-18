import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
import matplotlib.dates as mdates

def detect_compressor_cycles(
    df,
    time_col="timestamp",
    temp_col="value",
    resample_rule="10S",
    med_win="100S",
    ema_span=12,
    rise_slope_thr=2.0,
    rise_min_duration=pd.Timedelta("30s"),
    min_rise_delta=1.65,
    peak_prominence=1.0,
    max_rise_duration=pd.Timedelta("6m"),
    fall_slope_thr=-2.0,
    drop_pct_from_peak=0.5,
    min_off_time=pd.Timedelta("1m"),
):
    """
    Returns a list of cycles with indices & times:
    [
      {
        'start_idx': i0, 'peak_idx': ip, 'end_idx': i1,
        'start_time': t0, 'peak_time': tp, 'end_time': t1,
        'start_temp': T0, 'peak_temp': Tp, 'end_temp': T1
      }, ...
    ]
    """
    assert time_col in df.columns and temp_col in df.columns, "Missing required columns"

    # --- Prep: sort, keep only needed cols
    d0 = df[[time_col, temp_col]].dropna().copy()
    d0 = d0.sort_values(time_col)

    # If timestamps are strings/naive UTC, set tz as needed BEFORE this function.
    d0 = d0.set_index(time_col)

    # --- Resample to uniform cadence & smooth
    ds = d0[temp_col].resample(resample_rule).mean().interpolate("time")
    # robust smooth: median then EMA
    med = ds.rolling(med_win, center=True, min_periods=1).median()
    smooth = med.ewm(span=ema_span, adjust=False).mean()

    # --- Slope in °C/min using time-aware gradient
    t = smooth.index.view(np.int64) / 1e9  # seconds since epoch
    dt_sec = np.gradient(t)
    dT = np.gradient(smooth.values)
    slope_c_per_min = (dT / dt_sec) * 60.0
    slope = pd.Series(slope_c_per_min, index=smooth.index)

    # --- Helper to compute local baseline around a timestamp
    def local_baseline(idx, window="2m"):
        left = smooth.loc[:idx].last(window)
        return left.min() if len(left) else smooth.loc[idx]

    # --- Detect cycles
    cycles = []
    i = 0
    times = smooth.index
    n = len(times)

    # Convert durations to number of samples
    rule_seconds = pd.Timedelta(resample_rule).total_seconds()
    rise_min_n = int(max(1, rise_min_duration.total_seconds() / rule_seconds))
    max_rise_n = int(max(1, max_rise_duration.total_seconds() / rule_seconds))
    min_off_n  = int(max(1, min_off_time.total_seconds() / rule_seconds))

    while i < n:
        # 1) Find a rising segment: slope > rise_slope_thr for rise_min_n samples
        if i + rise_min_n >= n:
            break
        if (slope.iloc[i:i+rise_min_n] > rise_slope_thr).all():
            # Candidate start is the first index of that sustained rise
            start_idx = i
            start_time = times[start_idx]
            # Baseline at start
            base = local_baseline(start_time)
            # Ensure it’s a meaningful rise
            if (smooth.iloc[start_idx] - base) < 0.25:  # small guard; can tweak
                # advance a bit and continue
                i += 1
                continue

            # 2) Search for the peak within next max_rise_n samples or until slope turns negative significantly
            search_end = min(n-1, start_idx + max_rise_n)
            seg = smooth.iloc[start_idx:search_end+1]
            seg_slope = slope.iloc[start_idx:search_end+1]

            # Peak = local maximum where slope crosses from + to <= 0 (pick the highest temp)
            # We’ll just take the argmax in the rising window, but require prominence
            peak_rel = int(np.argmax(seg.values))
            peak_idx = start_idx + peak_rel
            peak_time = times[peak_idx]
            peak_temp = smooth.iloc[peak_idx]
            start_temp = smooth.iloc[start_idx]

            # Prominence check: peak must stand above min(start..peak)
            left_min = seg.iloc[:peak_rel+1].min() if peak_rel > 0 else start_temp
            prominence = peak_temp - left_min
            total_rise = peak_temp - start_temp

            if prominence < peak_prominence or total_rise < min_rise_delta:
                # Not a strong enough event; skip this start
                i = start_idx + 1
                continue

            # 3) Find end: either strong negative slope or drop X% from peak
            end_idx = None
            for j in range(peak_idx + 1, n):
                # Drop criterion
                current_temp = smooth.iloc[j]
                drop_ok = (peak_temp - current_temp) >= (total_rise * drop_pct_from_peak)
                # Slope criterion
                fall_ok = slope.iloc[j] <= fall_slope_thr
                if drop_ok or fall_ok:
                    end_idx = j
                    break

            if end_idx is None:
                # no end found; treat end as last point
                end_idx = n - 1

            cycles.append({
                "start_idx": start_idx,
                "peak_idx": peak_idx,
                "end_idx": end_idx,
                "start_time": times[start_idx],
                "peak_time": times[peak_idx],
                "end_time": times[end_idx],
                "start_temp": float(smooth.iloc[start_idx]),
                "peak_temp": float(peak_temp),
                "end_temp": float(smooth.iloc[end_idx]),
            })

            # Hysteresis: jump ahead to avoid overlapping detections
            i = max(end_idx + min_off_n, i + 1)
        else:
            i += 1

    # Return results + smoothed series for plotting
    out = {
        "cycles": cycles,
        "series": pd.DataFrame({
            "temp_raw": ds,
            "temp_smooth": smooth,
            "slope_c_per_min": slope
        })
    }
    return out


# ---------- Example usage & plotting ----------
def plot_cycles(df, time_col="timestamp", temp_col="value", tz_label="Europe/Oslo"):
    det = detect_compressor_cycles(df, time_col=time_col, temp_col=temp_col)

    ser = det["series"]
    cycles = det["cycles"]

    fig, ax = plt.subplots(figsize=(11, 5))
    # Plot
    ax.plot(ser.index, ser["temp_raw"], alpha=0.35, label="Temp (raw)")
    ax.plot(ser.index, ser["temp_smooth"], linewidth=2, label="Temp (smoothed)")

    # Mark cycles
    for c in cycles:
        print("Cycle: start", c["start_time"], "peak", c["peak_time"], "end", c["end_time"], "duration", c["end_time"] - c["start_time"])
        t0, tp, t1 = c["start_time"], c["peak_time"], c["end_time"]
        ax.axvspan(t0, t1, alpha=0.15, label="Compressor ON" if c == cycles[0] else None)
        ax.scatter([t0], [c["start_temp"]], marker="^", s=60, label="Start" if c == cycles[0] else None)
        ax.scatter([tp], [c["peak_temp"]], marker="o", s=40, label="Peak" if c == cycles[0] else None)
        ax.scatter([t1], [c["end_temp"]], marker="v", s=60, label="Stop" if c == cycles[0] else None)
        
    

    ax.set_ylabel("Temperature (°C)")
    ax.set_xlabel(f"Timestamp ({tz_label})")
    ax.grid(True, which="both", linestyle="--", alpha=0.7)
    ax.legend(loc="best")

    ax.xaxis.set_major_formatter(mdates.DateFormatter("%d-%m %H:%M"))
    fig.autofmt_xdate()
    plt.tight_layout()
    plt.show()

    return det
